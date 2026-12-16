/* XPS Plot — High-DPI Canvas XPS Spectrum & Residual Plotter with SVG/PNG Export */
(function () {
  'use strict';

  const PALETTE = ['#60a5fa', '#f59e0b', '#10b981', '#f472b6', '#a78bfa', '#22d3ee', '#fb7185', '#a3e635'];

  class XPSPlot {
    constructor(canvas, callbacks) {
      this.canvas = canvas;
      this.ctx = canvas.getContext('2d');
      this.cb = callbacks || {};
      this.state = null;
      this.zoomX = null; // [xLeft, xRight] in current display axis (BE or KE)
      this.drag = null;
      this.lastBox = null;

      window.addEventListener('resize', () => this.render());
      this._bindEvents();
    }

    setState(st) {
      this.state = st;
      this.render();
    }

    resetZoom() {
      this.zoomX = null;
      this.render();
    }

    _getAxisX(blk) {
      return this.state.useKE ? blk.x_ke : blk.x_be;
    }

    _dataBounds() {
      const blocks = this.state.displayBlocks;
      let xMin = Infinity, xMax = -Infinity, yMin = Infinity, yMax = -Infinity;
      for (const blk of blocks) {
        const xs = this._getAxisX(blk);
        for (let i = 0; i < xs.length; i++) {
          if (xs[i] < xMin) xMin = xs[i];
          if (xs[i] > xMax) xMax = xs[i];
          if (blk.y[i] < yMin) yMin = blk.y[i];
          if (blk.y[i] > yMax) yMax = blk.y[i];
        }
      }
      if (!Number.isFinite(xMin)) return { xMin: 0, xMax: 100, yMin: 0, yMax: 1 };
      const pad = Math.max((yMax - yMin) * 0.08, 1);
      return { xMin, xMax, yMin: yMin - pad * 0.35, yMax: yMax + pad };
    }

    _visibleRange(bounds) {
      let x0 = this.zoomX ? this.zoomX[0] : bounds.xMin;
      let x1 = this.zoomX ? this.zoomX[1] : bounds.xMax;
      if (x0 > x1) [x0, x1] = [x1, x0];
      const rev = !this.state.useKE && this.state.reverseBE;
      return { lo: x0, hi: x1, left: rev ? x1 : x0, right: rev ? x0 : x1, rev };
    }

    _toScreenX(xv, box, xr) {
      return box.x + ((xv - xr.left) / (xr.right - xr.left || 1)) * box.w;
    }

    _toDataX(px, box, xr) {
      return xr.left + ((px - box.x) / (box.w || 1)) * (xr.right - xr.left);
    }

    _toScreenY(yv, box, yMin, yMax) {
      return box.y + box.h - ((yv - yMin) / (yMax - yMin || 1)) * box.h;
    }

    _compHandles() {
      const active = this.state && this.state.activeBlock;
      if (!active || !active.fitResult || !active.fitResult.components || !this.lastBox) return [];
      const { mainBox, xr, yMin, yMax } = this.lastBox;
      const fr = active.fitResult;
      const reg = active.regions && active.regions[this.state.activeRegionIdx];
      const bgArr = reg && reg.bg && reg.bg.length === fr.x.length ? reg.bg : null;
      const out = [];
      fr.components.forEach((comp, cIdx) => {
        const apexX = this.state.useKE ? active.hv - comp.pos : comp.pos;
        if (apexX < xr.lo || apexX > xr.hi) return;
        let maxY = -Infinity, maxI = 0;
        comp.y.forEach((v, k) => { if (v > maxY) { maxY = v; maxI = k; } });
        const bgVal = bgArr ? bgArr[maxI] : Math.min(...comp.y);
        const halfY = bgVal + 0.5 * (maxY - bgVal);
        const sxApex = this._toScreenX(apexX, mainBox, xr);
        const syApex = this._toScreenY(maxY, mainBox, yMin, yMax);
        const syHalf = this._toScreenY(halfY, mainBox, yMin, yMax);
        const sxL = this._toScreenX(apexX - 0.5 * comp.fwhm, mainBox, xr);
        const sxR = this._toScreenX(apexX + 0.5 * comp.fwhm, mainBox, xr);
        out.push({ cIdx, sxApex, syApex, syHalf, sxL, sxR, maxY, bgVal });
      });
      return out;
    }

    _hitHandle(px, py) {
      const handles = this._compHandles();
      const selIdx = this.state.activeCompIdx ?? -1;
      for (const h of handles) {
        if (h.cIdx === selIdx) {
          if (Math.hypot(px - h.sxL, py - h.syHalf) <= 8 || Math.hypot(px - h.sxR, py - h.syHalf) <= 8) {
            return { kind: 'comp-fwhm', compIndex: h.cIdx, handle: h };
          }
        }
        if (Math.hypot(px - h.sxApex, py - h.syApex) <= 8) {
          return { kind: 'comp-apex', compIndex: h.cIdx, handle: h };
        }
      }
      return null;
    }

    _bindEvents() {
      const c = this.canvas;
      c.addEventListener('mousedown', (e) => {
        if (!this.state || !this.state.displayBlocks.length || !this.lastBox) return;
        const rect = c.getBoundingClientRect();
        const px = e.clientX - rect.left;
        const py = e.clientY - rect.top;
        const { mainBox, xr } = this.lastBox;
        if (px < mainBox.x || px > mainBox.x + mainBox.w) return;

        // 1. Component apex / FWHM handle hit
        const hit = this._hitHandle(px, py);
        if (hit) {
          const active = this.state.activeBlock;
          const comp = active.components[hit.compIndex];
          if (comp) {
            this.state.activeCompIdx = hit.compIndex;
            if (this.cb.onSelectComponent) this.cb.onSelectComponent(hit.compIndex);
            this.drag = {
              kind: hit.kind,
              compIndex: hit.compIndex,
              origArea: comp.area,
              origHeight: Math.max(hit.handle.maxY - hit.handle.bgVal, 1e-3),
              bgVal: hit.handle.bgVal
            };
            this.render();
            return;
          }
        }

        // 2. Region edge handle on active block
        const active = this.state.activeBlock;
        if (active && active.regions && active.regions.length) {
          for (let i = 0; i < active.regions.length; i++) {
            const reg = active.regions[i];
            const e1 = this.state.useKE ? active.hv - reg.e_start : reg.e_start;
            const e2 = this.state.useKE ? active.hv - reg.e_end : reg.e_end;
            const sx1 = this._toScreenX(e1, mainBox, xr);
            const sx2 = this._toScreenX(e2, mainBox, xr);
            if (Math.abs(px - sx1) <= 7) {
              this.drag = { kind: 'reg-edge', regIndex: i, edge: 'e_start', startPx: px };
              return;
            }
            if (Math.abs(px - sx2) <= 7) {
              this.drag = { kind: 'reg-edge', regIndex: i, edge: 'e_end', startPx: px };
              return;
            }
          }
        }
        this.drag = { kind: 'zoom', startPx: px, curPx: px, startPy: py };
      });

      window.addEventListener('mousemove', (e) => {
        if (!this.state || !this.lastBox) return;
        const rect = this.canvas.getBoundingClientRect();
        const px = e.clientX - rect.left;
        const py = e.clientY - rect.top;
        const { mainBox, xr, yMin, yMax } = this.lastBox;

        if (px >= mainBox.x && px <= mainBox.x + mainBox.w && py >= mainBox.y && py <= mainBox.y + mainBox.h) {
          const xv = this._toDataX(px, mainBox, xr);
          const yv = yMin + ((mainBox.y + mainBox.h - py) / (mainBox.h || 1)) * (yMax - yMin);
          if (this.cb.onHover) this.cb.onHover(xv, yv, this.state.useKE ? 'KE' : 'BE');
          if (!this.drag) {
            const hit = this._hitHandle(px, py);
            this.canvas.style.cursor = hit ? (hit.kind === 'comp-fwhm' ? 'ew-resize' : 'grab') : 'crosshair';
          }
        }

        if (!this.drag) return;
        if (this.drag.kind === 'zoom') {
          this.drag.curPx = px;
          this.render();
        } else if (this.drag.kind === 'reg-edge') {
          const xv = this._toDataX(Math.max(mainBox.x, Math.min(mainBox.x + mainBox.w, px)), mainBox, xr);
          const active = this.state.activeBlock;
          const be = this.state.useKE ? active.hv - xv : xv;
          active.regions[this.drag.regIndex][this.drag.edge] = +be.toFixed(3);
          this.render();
        } else if (this.drag.kind === 'comp-apex' || this.drag.kind === 'comp-fwhm') {
          const active = this.state.activeBlock;
          const comp = active && active.components[this.drag.compIndex];
          if (!comp) return;
          const cx = Math.max(mainBox.x, Math.min(mainBox.x + mainBox.w, px));
          const cy = Math.max(mainBox.y, Math.min(mainBox.y + mainBox.h, py));
          const xv = this._toDataX(cx, mainBox, xr);
          const be = this.state.useKE ? active.hv - xv : xv;
          const yv = yMin + ((mainBox.y + mainBox.h - cy) / (mainBox.h || 1)) * (yMax - yMin);
          const patch = {};
          const cons = comp.constraints || {};
          if (this.drag.kind === 'comp-apex') {
            if (!comp.fix_pos && !(cons.pos_ref && cons.pos_ref.ref_id)) patch.pos = +be.toFixed(3);
            if (!comp.fix_area && !(cons.area_ref && cons.area_ref.ref_id)) {
              const newH = Math.max(10, yv - this.drag.bgVal);
              patch.area = Math.max(10, +(this.drag.origArea * (newH / this.drag.origHeight)).toFixed(1));
            }
          } else if (!comp.fix_fwhm && !(cons.fwhm_ref && cons.fwhm_ref.ref_id)) {
            patch.fwhm = Math.max(0.2, +(Math.abs(be - comp.pos) * 2.0).toFixed(3));
          }
          if (this.cb.onComponentDrag) this.cb.onComponentDrag(this.drag.compIndex, patch, false);
        }
      });

      window.addEventListener('mouseup', (e) => {
        if (!this.drag || !this.lastBox) return;
        const d = this.drag;
        this.drag = null;
        this.canvas.style.cursor = 'crosshair';
        const { mainBox, xr } = this.lastBox;

        if (d.kind === 'reg-edge') {
          if (this.cb.onRegionMoved) this.cb.onRegionMoved(d.regIndex);
          return;
        }
        if (d.kind === 'comp-apex' || d.kind === 'comp-fwhm') {
          if (this.cb.onComponentDrag) this.cb.onComponentDrag(d.compIndex, null, true);
          return;
        }

        if (d.kind === 'zoom') {
          const dx = Math.abs(d.curPx - d.startPx);
          if (dx < 5) {
            // Single click -> report clicked energy for DB/calibration lookup
            const xv = this._toDataX(d.startPx, mainBox, xr);
            const active = this.state.activeBlock;
            const be = this.state.useKE && active ? active.hv - xv : xv;
            if (this.cb.onPickBE) this.cb.onPickBE(be);
            this.render();
            return;
          }
          const xA = this._toDataX(d.startPx, mainBox, xr);
          const xB = this._toDataX(d.curPx, mainBox, xr);
          this.zoomX = [Math.min(xA, xB), Math.max(xA, xB)];
          this.render();
        }
      });

      c.addEventListener('dblclick', () => this.resetZoom());

      c.addEventListener('wheel', (e) => {
        if (!this.state || !this.lastBox) return;
        e.preventDefault();
        const rect = c.getBoundingClientRect();
        const px = e.clientX - rect.left;
        const { mainBox, xr } = this.lastBox;
        const center = this._toDataX(px, mainBox, xr);
        const factor = e.deltaY > 0 ? 1.2 : 0.82;
        const lo = center - (center - xr.lo) * factor;
        const hi = center + (xr.hi - center) * factor;
        this.zoomX = [Math.min(lo, hi), Math.max(lo, hi)];
        this.render();
      }, { passive: false });
    }

    _niceTicks(min, max, count) {
      const span = Math.abs(max - min);
      if (!(span > 0)) return [min];
      const step0 = span / Math.max(count, 2);
      const mag = Math.pow(10, Math.floor(Math.log10(step0)));
      const norm = step0 / mag;
      const mult = norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10;
      const step = mult * mag;
      const start = Math.ceil(Math.min(min, max) / step) * step;
      const end = Math.floor(Math.max(min, max) / step) * step;
      const ticks = [];
      for (let v = start; v <= end + step * 1e-6; v += step) {
        ticks.push(+v.toPrecision(10));
      }
      return ticks;
    }

    render() {
      const canvas = this.canvas;
      const wrap = canvas.parentElement;
      const w = wrap.clientWidth || 600;
      const h = wrap.clientHeight || 360;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      const ctx = this.ctx;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      this._drawScene(ctx, w, h, !!(this.state && this.state.lightMode), false);
    }

    _drawScene(ctx, w, h, lightExport, hideHandles) {
      const bgCol = lightExport ? '#ffffff' : '#0f131a';
      const gridCol = lightExport ? '#e5e7eb' : '#1e2736';
      const axisCol = lightExport ? '#374151' : '#64748b';
      const textCol = lightExport ? '#111827' : '#cbd5e1';

      ctx.fillStyle = bgCol;
      ctx.fillRect(0, 0, w, h);

      if (!this.state || !this.state.displayBlocks.length) {
        ctx.fillStyle = axisCol;
        ctx.font = '14px system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText('Open an XPS file (.vgd, .vgp, .vms, .avg, .spe, .txt, .xy) or pick a Demo', w / 2, h / 2);
        return;
      }

      const bounds = this._dataBounds();
      const xr = this._visibleRange(bounds);
      const active = this.state.activeBlock;
      const showRes = this.state.showResidual && active && active.fitResult && active.fitResult.residual;

      const padL = 68, padR = 22, padT = 16, padB = 42;
      const resH = showRes ? Math.min(82, Math.round(h * 0.22)) : 0;
      const gap = showRes ? 10 : 0;
      const resBox = { x: padL, y: padT, w: w - padL - padR, h: resH };
      const mainBox = { x: padL, y: padT + resH + gap, w: w - padL - padR, h: h - padT - resH - gap - padB };

      // Compute visible Y range inside zoomed X range
      let yMin = Infinity, yMax = -Infinity;
      for (const blk of this.state.displayBlocks) {
        const xs = this._getAxisX(blk);
        for (let i = 0; i < xs.length; i++) {
          if (xs[i] >= xr.lo - 1e-6 && xs[i] <= xr.hi + 1e-6) {
            if (blk.y[i] < yMin) yMin = blk.y[i];
            if (blk.y[i] > yMax) yMax = blk.y[i];
          }
        }
      }
      if (!Number.isFinite(yMin)) { yMin = bounds.yMin; yMax = bounds.yMax; }
      const yPad = Math.max((yMax - yMin) * 0.08, 1);
      yMin -= yPad * 0.25;
      yMax += yPad;

      this.lastBox = { mainBox, resBox, xr, yMin, yMax };

      // Grid lines
      ctx.strokeStyle = gridCol;
      ctx.lineWidth = 1;
      const xTicks = this._niceTicks(xr.lo, xr.hi, Math.max(4, Math.floor(mainBox.w / 90)));
      const yTicks = this._niceTicks(yMin, yMax, Math.max(4, Math.floor(mainBox.h / 55)));
      xTicks.forEach((tv) => {
        const sx = this._toScreenX(tv, mainBox, xr);
        ctx.beginPath(); ctx.moveTo(sx, mainBox.y); ctx.lineTo(sx, mainBox.y + mainBox.h); ctx.stroke();
        if (showRes) {
          ctx.beginPath(); ctx.moveTo(sx, resBox.y); ctx.lineTo(sx, resBox.y + resBox.h); ctx.stroke();
        }
      });
      yTicks.forEach((tv) => {
        const sy = this._toScreenY(tv, mainBox, yMin, yMax);
        ctx.beginPath(); ctx.moveTo(mainBox.x, sy); ctx.lineTo(mainBox.x + mainBox.w, sy); ctx.stroke();
      });

      // Region background shading & boundaries for active block
      if (active && active.regions && active.regions.length) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(mainBox.x, mainBox.y, mainBox.w, mainBox.h);
        ctx.clip();

        active.regions.forEach((reg, rIdx) => {
          const e1 = this.state.useKE ? active.hv - reg.e_start : reg.e_start;
          const e2 = this.state.useKE ? active.hv - reg.e_end : reg.e_end;
          const sx1 = this._toScreenX(e1, mainBox, xr);
          const sx2 = this._toScreenX(e2, mainBox, xr);
          const rx = Math.min(sx1, sx2);
          const rw = Math.abs(sx2 - sx1);
          ctx.fillStyle = rIdx === this.state.activeRegionIdx ? 'rgba(59, 130, 246, 0.08)' : 'rgba(148, 163, 184, 0.05)';
          ctx.fillRect(rx, mainBox.y, rw, mainBox.h);

          // Region boundary vertical handles
          ctx.strokeStyle = rIdx === this.state.activeRegionIdx ? '#3b82f6' : '#64748b';
          ctx.setLineDash([4, 3]);
          ctx.beginPath(); ctx.moveTo(sx1, mainBox.y); ctx.lineTo(sx1, mainBox.y + mainBox.h); ctx.stroke();
          ctx.beginPath(); ctx.moveTo(sx2, mainBox.y); ctx.lineTo(sx2, mainBox.y + mainBox.h); ctx.stroke();
          ctx.setLineDash([]);

          // Background curve
          if (reg.x && reg.bg && reg.x.length === reg.bg.length) {
            ctx.strokeStyle = '#f59e0b';
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            for (let i = 0; i < reg.x.length; i++) {
              const xv = this.state.useKE ? active.hv - reg.x[i] : reg.x[i];
              const sx = this._toScreenX(xv, mainBox, xr);
              const sy = this._toScreenY(reg.bg[i], mainBox, yMin, yMax);
              if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
            }
            ctx.stroke();
          }
        });
        ctx.restore();
      }

      // Draw fitted components + envelope on active block
      if (active && active.fitResult && active.fitResult.components) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(mainBox.x, mainBox.y, mainBox.w, mainBox.h);
        ctx.clip();

        const fr = active.fitResult;
        const reg = active.regions[this.state.activeRegionIdx];
        const bgArr = reg && reg.bg ? reg.bg : null;

        fr.components.forEach((comp, cIdx) => {
          const col = PALETTE[(cIdx + 1) % PALETTE.length];
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          for (let i = 0; i < fr.x.length; i++) {
            const xv = this.state.useKE ? active.hv - fr.x[i] : fr.x[i];
            const sx = this._toScreenX(xv, mainBox, xr);
            const sy = this._toScreenY(comp.y[i], mainBox, yMin, yMax);
            if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
          }
          ctx.stroke();

          // Subtle fill down to background
          if (bgArr && bgArr.length === fr.x.length) {
            ctx.fillStyle = col + '26';
            ctx.beginPath();
            for (let i = 0; i < fr.x.length; i++) {
              const xv = this.state.useKE ? active.hv - fr.x[i] : fr.x[i];
              const sx = this._toScreenX(xv, mainBox, xr);
              const sy = this._toScreenY(comp.y[i], mainBox, yMin, yMax);
              if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
            }
            for (let i = fr.x.length - 1; i >= 0; i--) {
              const xv = this.state.useKE ? active.hv - fr.x[i] : fr.x[i];
              ctx.lineTo(this._toScreenX(xv, mainBox, xr), this._toScreenY(bgArr[i], mainBox, yMin, yMax));
            }
            ctx.closePath();
            ctx.fill();
          }

          // Peak label near apex + interactive handles
          const apexX = this.state.useKE ? active.hv - comp.pos : comp.pos;
          if (apexX >= xr.lo && apexX <= xr.hi) {
            const sx = this._toScreenX(apexX, mainBox, xr);
            let maxY = -Infinity, maxI = 0;
            comp.y.forEach((v, k) => { if (v > maxY) { maxY = v; maxI = k; } });
            const syApex = this._toScreenY(maxY, mainBox, yMin, yMax);
            const sy = Math.max(mainBox.y + 14, syApex - 8);
            const isSel = cIdx === (this.state.activeCompIdx ?? -1);
            ctx.fillStyle = col;
            ctx.font = (isSel ? 'bold ' : '') + '11px system-ui, sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText(comp.name, sx, sy);

            if (!hideHandles) {
              // Apex handle
              ctx.beginPath();
              ctx.arc(sx, syApex, isSel ? 5.5 : 3.5, 0, Math.PI * 2);
              ctx.fillStyle = isSel ? '#ffffff' : col;
              ctx.fill();
              ctx.lineWidth = 1.6;
              ctx.strokeStyle = col;
              ctx.stroke();

              // FWHM half-height handles on selected component
              if (isSel) {
                const bgVal = bgArr ? bgArr[maxI] : Math.min(...comp.y);
                const syHalf = this._toScreenY(bgVal + 0.5 * (maxY - bgVal), mainBox, yMin, yMax);
                const sxL = this._toScreenX(apexX - 0.5 * comp.fwhm, mainBox, xr);
                const sxR = this._toScreenX(apexX + 0.5 * comp.fwhm, mainBox, xr);
                ctx.strokeStyle = col;
                ctx.lineWidth = 1.2;
                ctx.setLineDash([3, 2]);
                ctx.beginPath(); ctx.moveTo(sxL, syHalf); ctx.lineTo(sxR, syHalf); ctx.stroke();
                ctx.setLineDash([]);
                [sxL, sxR].forEach((hx) => {
                  ctx.fillStyle = '#ffffff';
                  ctx.fillRect(hx - 3.5, syHalf - 3.5, 7, 7);
                  ctx.strokeRect(hx - 3.5, syHalf - 3.5, 7, 7);
                });
              }
            }
          }
        });

        // Sum envelope
        if (fr.envelope) {
          ctx.strokeStyle = lightExport ? '#dc2626' : '#f43f5e';
          ctx.lineWidth = 2;
          ctx.beginPath();
          for (let i = 0; i < fr.x.length; i++) {
            const xv = this.state.useKE ? active.hv - fr.x[i] : fr.x[i];
            const sx = this._toScreenX(xv, mainBox, xr);
            const sy = this._toScreenY(fr.envelope[i], mainBox, yMin, yMax);
            if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
          }
          ctx.stroke();
        }
        ctx.restore();
      }

      // Draw experimental spectra
      ctx.save();
      ctx.beginPath();
      ctx.rect(mainBox.x, mainBox.y, mainBox.w, mainBox.h);
      ctx.clip();
      this.state.displayBlocks.forEach((blk, bIdx) => {
        const xs = this._getAxisX(blk);
        const col = blk === active ? (lightExport ? '#111827' : '#e2e8f0') : PALETTE[bIdx % PALETTE.length];
        ctx.strokeStyle = col;
        ctx.lineWidth = blk === active ? 1.8 : 1.4;
        ctx.beginPath();
        for (let i = 0; i < xs.length; i++) {
          const sx = this._toScreenX(xs[i], mainBox, xr);
          const sy = this._toScreenY(blk.y[i], mainBox, yMin, yMax);
          if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
        }
        ctx.stroke();
      });

      // Reference markers from Compound / Oxide DB
      const markerCol = lightExport ? '#0284c7' : '#22d3ee';
      (this.state.markers || []).forEach((m) => {
        const xv = this.state.useKE && active ? active.hv - m.be : m.be;
        if (xv < xr.lo || xv > xr.hi) return;
        const sx = this._toScreenX(xv, mainBox, xr);
        ctx.strokeStyle = markerCol;
        ctx.lineWidth = 1.2;
        ctx.setLineDash([5, 4]);
        ctx.beginPath(); ctx.moveTo(sx, mainBox.y); ctx.lineTo(sx, mainBox.y + mainBox.h); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = markerCol;
        ctx.font = 'bold 11px system-ui, sans-serif';
        ctx.textAlign = 'left';
        ctx.fillText(`${m.label} (${m.be.toFixed(1)})`, sx + 4, mainBox.y + 16);
      });
      ctx.restore();

      // Residual subplot
      if (showRes) {
        const fr = active.fitResult;
        const rMax = Math.max(1e-6, ...fr.residual.map((v) => Math.abs(v))) * 1.15;
        ctx.strokeStyle = axisCol;
        ctx.strokeRect(resBox.x, resBox.y, resBox.w, resBox.h);
        const y0 = this._toScreenY(0, resBox, -rMax, rMax);
        ctx.strokeStyle = gridCol;
        ctx.beginPath(); ctx.moveTo(resBox.x, y0); ctx.lineTo(resBox.x + resBox.w, y0); ctx.stroke();

        ctx.save();
        ctx.beginPath();
        ctx.rect(resBox.x, resBox.y, resBox.w, resBox.h);
        ctx.clip();
        ctx.strokeStyle = '#34d399';
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        for (let i = 0; i < fr.x.length; i++) {
          const xv = this.state.useKE ? active.hv - fr.x[i] : fr.x[i];
          const sx = this._toScreenX(xv, resBox, xr);
          const sy = this._toScreenY(fr.residual[i], resBox, -rMax, rMax);
          if (i === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
        }
        ctx.stroke();
        ctx.restore();

        ctx.fillStyle = textCol;
        ctx.font = '10px ui-monospace, monospace';
        ctx.textAlign = 'left';
        ctx.fillText(`Residual (STD=${fr.residual_std.toFixed(2)}, Red.χ²=${fr.reduced_chi2.toFixed(2)})`, resBox.x + 6, resBox.y + 12);
      }

      // Main box & tick labels
      ctx.strokeStyle = axisCol;
      ctx.lineWidth = 1;
      ctx.strokeRect(mainBox.x, mainBox.y, mainBox.w, mainBox.h);

      ctx.fillStyle = textCol;
      ctx.font = '11px ui-monospace, monospace';
      ctx.textAlign = 'center';
      xTicks.forEach((tv) => {
        const sx = this._toScreenX(tv, mainBox, xr);
        ctx.beginPath(); ctx.moveTo(sx, mainBox.y + mainBox.h); ctx.lineTo(sx, mainBox.y + mainBox.h + 4); ctx.stroke();
        ctx.fillText(String(tv), sx, mainBox.y + mainBox.h + 16);
      });

      ctx.textAlign = 'right';
      yTicks.forEach((tv) => {
        const sy = this._toScreenY(tv, mainBox, yMin, yMax);
        ctx.beginPath(); ctx.moveTo(mainBox.x - 4, sy); ctx.lineTo(mainBox.x, sy); ctx.stroke();
        const label = Math.abs(tv) >= 1e5 ? tv.toExponential(1) : String(tv);
        ctx.fillText(label, mainBox.x - 7, sy + 4);
      });

      ctx.textAlign = 'center';
      ctx.font = '12px system-ui, sans-serif';
      ctx.fillText(this.state.useKE ? 'Kinetic Energy (eV)' : 'Binding Energy (eV)', mainBox.x + mainBox.w / 2, h - 6);

      ctx.save();
      ctx.translate(15, mainBox.y + mainBox.h / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.fillText('Intensity (counts)', 0, 0);
      ctx.restore();

      // Zoom selection overlay
      if (this.drag && this.drag.kind === 'zoom') {
        const x1 = Math.min(this.drag.startPx, this.drag.curPx);
        const x2 = Math.max(this.drag.startPx, this.drag.curPx);
        ctx.fillStyle = 'rgba(59, 130, 246, 0.18)';
        ctx.fillRect(x1, mainBox.y, x2 - x1, mainBox.h);
      }
    }

    exportPNG() {
      const off = document.createElement('canvas');
      off.width = 1400;
      off.height = 840;
      const octx = off.getContext('2d');
      this._drawScene(octx, 1400, 840, true, true);
      return off.toDataURL('image/png');
    }

    exportSVG() {
      if (!this.state || !this.state.displayBlocks.length) return '';
      const w = 960, h = 580;
      const bounds = this._dataBounds();
      const xr = this._visibleRange(bounds);
      const active = this.state.activeBlock;
      const mainBox = { x: 76, y: 24, w: w - 104, h: h - 76 };

      let yMin = Infinity, yMax = -Infinity;
      for (const blk of this.state.displayBlocks) {
        const xs = this._getAxisX(blk);
        for (let i = 0; i < xs.length; i++) {
          if (xs[i] >= xr.lo - 1e-6 && xs[i] <= xr.hi + 1e-6) {
            if (blk.y[i] < yMin) yMin = blk.y[i];
            if (blk.y[i] > yMax) yMax = blk.y[i];
          }
        }
      }
      if (!Number.isFinite(yMin)) { yMin = bounds.yMin; yMax = bounds.yMax; }
      const yPad = Math.max((yMax - yMin) * 0.08, 1);
      yMin -= yPad * 0.25; yMax += yPad;

      const escXml = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      const hasRes = !!(this.state.showResidual && active && active.fitResult && active.fitResult.residual);
      const resH = hasRes ? 76 : 0;
      const resGap = hasRes ? 14 : 0;
      const plotBox = { x: mainBox.x, y: mainBox.y + resH + resGap, w: mainBox.w, h: mainBox.h - resH - resGap };
      const resBox = { x: mainBox.x, y: mainBox.y, w: mainBox.w, h: resH };

      const pts = (xs, ys, box = plotBox, loY = yMin, hiY = yMax) => xs.map((x, i) => `${this._toScreenX(x, box, xr).toFixed(2)},${this._toScreenY(ys[i], box, loY, hiY).toFixed(2)}`).join(' ');
      const lines = [`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="background:#fff;font-family:sans-serif">`];
      lines.push(`<rect x="${plotBox.x}" y="${plotBox.y}" width="${plotBox.w}" height="${plotBox.h}" fill="none" stroke="#222" stroke-width="1.2"/>`);

      if (active && active.regions) {
        active.regions.forEach((reg) => {
          if (reg.x && reg.bg) {
            const rx = reg.x.map((v) => this.state.useKE ? active.hv - v : v);
            lines.push(`<polyline fill="none" stroke="#d97706" stroke-width="1.4" points="${pts(rx, reg.bg)}"/>`);
          }
        });
      }
      if (active && active.fitResult) {
        const fr = active.fitResult;
        const fx = fr.x.map((v) => this.state.useKE ? active.hv - v : v);
        const reg = active.regions && active.regions[this.state.activeRegionIdx];
        const bgArr = reg && reg.bg && reg.bg.length === fx.length ? reg.bg : null;

        fr.components.forEach((c, idx) => {
          const col = PALETTE[(idx + 1) % PALETTE.length];
          if (bgArr) {
            const topPts = pts(fx, c.y);
            const botPts = fx.slice().reverse().map((xv, ri) => `${this._toScreenX(xv, plotBox, xr).toFixed(2)},${this._toScreenY(bgArr[bgArr.length - 1 - ri], plotBox, yMin, yMax).toFixed(2)}`).join(' ');
            lines.push(`<polygon fill="${col}" fill-opacity="0.14" stroke="none" points="${topPts} ${botPts}"/>`);
          }
          lines.push(`<polyline fill="none" stroke="${col}" stroke-width="1.4" points="${pts(fx, c.y)}"/>`);
          const apexX = this.state.useKE ? active.hv - c.pos : c.pos;
          if (apexX >= xr.lo && apexX <= xr.hi) {
            let maxY = -Infinity;
            c.y.forEach((v) => { if (v > maxY) maxY = v; });
            const sx = this._toScreenX(apexX, plotBox, xr);
            const sy = Math.max(plotBox.y + 14, this._toScreenY(maxY, plotBox, yMin, yMax) - 6);
            lines.push(`<text x="${sx.toFixed(1)}" y="${sy.toFixed(1)}" font-size="10" font-weight="600" fill="${col}" text-anchor="middle">${escXml(c.name)}</text>`);
          }
        });
        if (fr.envelope) lines.push(`<polyline fill="none" stroke="#dc2626" stroke-width="1.8" points="${pts(fx, fr.envelope)}"/>`);

        if (hasRes) {
          let rMax = 1;
          fr.residual.forEach((v) => { if (Math.abs(v) > rMax) rMax = Math.abs(v); });
          rMax *= 1.15;
          const zeroY = this._toScreenY(0, resBox, -rMax, rMax);
          lines.push(`<rect x="${resBox.x}" y="${resBox.y}" width="${resBox.w}" height="${resBox.h}" fill="none" stroke="#999" stroke-width="0.9"/>`);
          lines.push(`<line x1="${resBox.x}" y1="${zeroY.toFixed(1)}" x2="${resBox.x + resBox.w}" y2="${zeroY.toFixed(1)}" stroke="#bbb" stroke-dasharray="3,3"/>`);
          lines.push(`<polyline fill="none" stroke="#059669" stroke-width="1.2" points="${pts(fx, fr.residual, resBox, -rMax, rMax)}"/>`);
          lines.push(`<text x="${resBox.x + 6}" y="${resBox.y + 13}" font-size="10" fill="#555">Residual (σ=${(fr.residual_std ?? 0).toFixed(1)})</text>`);
        }
      }
      this.state.displayBlocks.forEach((blk, idx) => {
        const xs = this._getAxisX(blk);
        const col = blk === active ? '#111' : PALETTE[idx % PALETTE.length];
        lines.push(`<polyline fill="none" stroke="${col}" stroke-width="1.5" points="${pts(xs, blk.y)}"/>`);
      });

      // Component legend
      if (active && active.fitResult && active.fitResult.components && active.fitResult.components.length) {
        const cs = active.fitResult.components;
        const lx = plotBox.x + plotBox.w - 235;
        const ly = plotBox.y + 8;
        const lh = 16 + cs.length * 15;
        lines.push(`<rect x="${lx}" y="${ly}" width="227" height="${lh}" rx="4" fill="#ffffff" fill-opacity="0.9" stroke="#cbd5e1"/>`);
        cs.forEach((c, idx) => {
          const col = PALETTE[(idx + 1) % PALETTE.length];
          const cy = ly + 17 + idx * 15;
          lines.push(`<line x1="${lx + 8}" y1="${cy - 4}" x2="${lx + 22}" y2="${cy - 4}" stroke="${col}" stroke-width="2"/>`);
          lines.push(`<text x="${lx + 27}" y="${cy}" font-size="10" fill="#1e293b">${escXml(c.name)} (${c.pos.toFixed(2)} eV, W=${c.fwhm.toFixed(2)})</text>`);
        });
      }

      this._niceTicks(xr.lo, xr.hi, 8).forEach((tv) => {
        const sx = this._toScreenX(tv, plotBox, xr);
        lines.push(`<text x="${sx.toFixed(1)}" y="${plotBox.y + plotBox.h + 18}" font-size="11" text-anchor="middle">${tv}</text>`);
      });
      this._niceTicks(yMin, yMax, 6).forEach((tv) => {
        const sy = this._toScreenY(tv, plotBox, yMin, yMax);
        lines.push(`<text x="${plotBox.x - 8}" y="${(sy + 4).toFixed(1)}" font-size="11" text-anchor="end">${tv}</text>`);
      });
      lines.push(`<text x="${plotBox.x + plotBox.w / 2}" y="${h - 10}" font-size="12" text-anchor="middle">${this.state.useKE ? 'Kinetic Energy (eV)' : 'Binding Energy (eV)'}</text>`);
      lines.push('</svg>');
      return lines.join('\n');
    }
  }

  window.XPSPlot = XPSPlot;
})();
