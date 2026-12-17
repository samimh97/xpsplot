/* XPS Plot — Application State, API Wiring & CasaXPS-style Inspector */
(function () {
  'use strict';

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');

  const state = {
    blocks: [],
    activeIdx: -1,
    checked: new Set(),
    activeRegionIdx: 0,
    activeCompIdx: 0,
    useKE: false,
    reverseBE: true,
    showResidual: true,
    overlayChecked: false,
    markers: [],
    quantSource: 'Al',
    dbItems: [],
    theme: localStorage.getItem('xpslab-theme') || 'dark'
  };
  const COMP_PALETTE = ['#3b82f6', '#10b981', '#f59e0b', '#ec4899', '#8b5cf6', '#06b6d4', '#eab308', '#ef4444'];

  function applyTheme(theme) {
    state.theme = theme === 'light' ? 'light' : 'dark';
    document.documentElement.dataset.theme = state.theme;
    localStorage.setItem('xpslab-theme', state.theme);
    const btn = $('#btnTheme');
    if (btn) btn.textContent = state.theme === 'light' ? '🌙 Dark' : '☀ Light';
    renderPlot();
  }

  let compCounter = 1;
  let toastTimer = null;
  let usePyodide = false;

  function toast(msg, isErr) {
    const t = $('#toast');
    t.textContent = msg;
    t.className = 'toast' + (isErr ? ' err' : '');
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, isErr ? 5500 : 2800);
  }

  async function api(path, body) {
    if (usePyodide && window.XPSPyodideBridge) {
      return window.XPSPyodideBridge.call(path, body, (msg) => { $('#plotTitle').textContent = msg; });
    }
    const opts = body !== undefined
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : { method: 'GET' };
    const res = await fetch(path, opts);
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { const j = await res.json(); if (j.error) msg = j.error; } catch (_) {}
      throw new Error(msg);
    }
    const ct = res.headers.get('Content-Type') || '';
    if (ct.includes('application/json')) return res.json();
    return res.blob();
  }

  function activeBlock() {
    return state.activeIdx >= 0 && state.activeIdx < state.blocks.length ? state.blocks[state.activeIdx] : null;
  }

  function renderPlot() {
    const blk = activeBlock();
    const displayBlocks = [];
    if (state.overlayChecked) {
      state.blocks.forEach((b, i) => { if (state.checked.has(i)) displayBlocks.push(b); });
    }
    if (blk && !displayBlocks.includes(blk)) displayBlocks.unshift(blk);

    $('#plotTitle').textContent = blk
      ? `${blk.name}  |  hv=${blk.hv} eV  |  PE=${blk.pass_energy ?? '—'}  |  ${blk.x_be.length} pts`
      : 'No spectrum loaded — open a .vgd, .vgp, .vms, .txt, .xy file or choose a Demo';

    plotter.setState({
      displayBlocks,
      activeBlock: blk,
      activeRegionIdx: state.activeRegionIdx,
      activeCompIdx: state.activeCompIdx,
      useKE: state.useKE,
      reverseBE: state.reverseBE,
      showResidual: state.showResidual,
      markers: state.markers,
      lightMode: state.theme === 'light'
    });
  }

  function renderBlocks() {
    const list = $('#blockList');
    if (!state.blocks.length) {
      list.innerHTML = '<div class="muted" style="padding:12px">No blocks loaded yet.</div>';
      $('#blockMeta').textContent = '';
      return;
    }
    list.innerHTML = state.blocks.map((b, i) => `
      <div class="block-item ${i === state.activeIdx ? 'active' : ''}" data-idx="${i}">
        <input type="checkbox" data-chk="${i}" ${state.checked.has(i) ? 'checked' : ''}>
        <div class="block-info">
          <div class="block-name">${esc(b.name)}</div>
          <div class="block-sub">${esc(b.source_format)} · ${b.x_be.length} pts · R:${(b.regions || []).length} C:${(b.components || []).length}</div>
        </div>
      </div>
    `).join('');

    const blk = activeBlock();
    if (blk) {
      const lo = Math.min(...blk.x_be).toFixed(2);
      const hi = Math.max(...blk.x_be).toFixed(2);
      $('#blockMeta').textContent = [
        `Element: ${blk.element || '—'} ${blk.transition || ''}`,
        `BE Range: ${hi} .. ${lo} eV`,
        `Source hv: ${blk.hv} eV | Mode: ${blk.scan_mode || 'FAT'}`,
        `Pass E: ${blk.pass_energy ?? '—'} | Sweeps: ${blk.sweeps ?? 1}`,
        `Charge Shift: ${(blk.charge_shift || 0) >= 0 ? '+' : ''}${(blk.charge_shift || 0).toFixed(3)} eV`,
        blk.metadata && blk.metadata.sample ? `Sample: ${blk.metadata.sample}` : ''
      ].filter(Boolean).join('\n');
    }
    const sh = blk ? (blk.charge_shift || 0) : 0;
    const badge = $('#calOffsetBadge');
    if (badge) {
      badge.textContent = `Shift: ${sh >= 0 ? '+' : ''}${sh.toFixed(2)} eV`;
      badge.classList.toggle('shifted', Math.abs(sh) > 1e-4);
    }
  }

  /* ---------- Regions & Background ---------- */
  async function recomputeRegionBg(blk, rIdx) {
    const reg = blk.regions[rIdx];
    if (!reg) return;
    const out = await api('/api/background', {
      x_be: blk.x_be,
      y: blk.y,
      method: reg.bg_type,
      e_start: reg.e_start,
      e_end: reg.e_end,
      avg_width: reg.avg_width || 1,
      params: { B: reg.tougaard_b || 2866, C: reg.tougaard_c || 1643, D: reg.tougaard_d || 0 }
    });
    reg.indices = out.indices;
    reg.x = out.x;
    reg.bg = out.bg;
    reg.area = out.area;
  }

  async function addDefaultRegion() {
    const blk = activeBlock();
    if (!blk) return toast('Load a spectrum first', true);
    const xMin = Math.min(...blk.x_be);
    const xMax = Math.max(...blk.x_be);
    const span = xMax - xMin;
    const eStart = +(xMax - span * 0.1).toFixed(2);
    const eEnd = +(xMin + span * 0.1).toFixed(2);

    let rsf = 1.0;
    let mass = 0.0;
    if (blk.element) {
      const r = await api(`/api/rsf?element=${encodeURIComponent(blk.element)}&orbital=${encodeURIComponent(blk.transition || '')}&source=${state.quantSource}`);
      if (r.match) { rsf = r.match.rsf; mass = r.match.atomic_mass; }
    }

    const reg = {
      name: `${blk.element || ''} ${blk.transition || ''}`.trim() || `Region ${blk.regions.length + 1}`,
      bg_type: 'Shirley',
      e_start: eStart,
      e_end: eEnd,
      avg_width: 2,
      rsf,
      atomic_mass: mass,
      tougaard_b: 2866,
      tougaard_c: 1643,
      tougaard_d: 0
    };
    blk.regions.push(reg);
    state.activeRegionIdx = blk.regions.length - 1;
    await recomputeRegionBg(blk, state.activeRegionIdx);
    renderAll();
  }

  function renderRegionsTable() {
    const blk = activeBlock();
    const wrap = $('#regionsTableWrap');
    if (!blk || !blk.regions.length) {
      wrap.innerHTML = '<div class="muted" style="padding:12px">No regions defined. Click "+ Add Region" to compute Shirley, Tougaard, or Linear backgrounds.</div>';
      return;
    }
    const bgs = ['Shirley', 'Smart Shirley', 'Linear', 'U 2 Tougaard', 'U 3 Tougaard', 'None'];
    wrap.innerHTML = `<table>
      <tr><th>Active</th><th>Name</th><th>Background</th><th>Start BE</th><th>End BE</th><th>Avg</th><th>RSF</th><th>Area</th><th></th></tr>
      ${blk.regions.map((r, i) => `<tr>
        <td><input type="radio" name="actReg" data-regsel="${i}" ${i === state.activeRegionIdx ? 'checked' : ''}></td>
        <td><input type="text" class="wide" data-reg="${i}:name" value="${esc(r.name)}"></td>
        <td><select data-reg="${i}:bg_type">${bgs.map((b) => `<option${b === r.bg_type ? ' selected' : ''}>${b}</option>`).join('')}</select></td>
        <td><input type="number" step="0.05" data-reg="${i}:e_start" value="${r.e_start}"></td>
        <td><input type="number" step="0.05" data-reg="${i}:e_end" value="${r.e_end}"></td>
        <td><input type="number" min="1" max="15" data-reg="${i}:avg_width" value="${r.avg_width || 1}" style="width:48px"></td>
        <td><input type="number" step="0.01" data-reg="${i}:rsf" value="${r.rsf ?? 1}"></td>
        <td class="mono">${r.area !== undefined ? r.area.toFixed(1) : '—'}</td>
        <td><button class="mini danger" data-regdel="${i}">✕</button></td>
      </tr>`).join('')}
    </table>`;
  }

  /* ---------- Components & Fitting ---------- */
  const LINESHAPES = ['GL(30)', 'GL(50)', 'SGL(30)', 'Voigt(30)', 'LA(1.5,2.4,60)', 'LF(1.5,2.4,50,60)', 'DS(0.15)'];

  async function ensureActiveRegion(blk) {
    if (!blk.regions.length) await addDefaultRegion();
    return blk.regions[state.activeRegionIdx] || blk.regions[0];
  }

  async function addPeak(opts) {
    const blk = activeBlock();
    if (!blk) return toast('Load a spectrum first', true);
    const reg = await ensureActiveRegion(blk);
    const o = opts || {};
    let defaultPos = o.pos;
    let estArea = o.area;
    const idx = reg.indices || [];
    const fwhmVal = o.fwhm || 1.2;
    if (defaultPos === undefined || estArea === undefined) {
      let bestI = idx[0] ?? 0, bestY = -Infinity, bestRegPos = 0;
      idx.forEach((k, rk) => { if (blk.y[k] > bestY) { bestY = blk.y[k]; bestI = k; bestRegPos = rk; } });
      if (defaultPos === undefined) {
        defaultPos = idx.length ? +blk.x_be[bestI].toFixed(2) : +(0.5 * (reg.e_start + reg.e_end)).toFixed(2);
      }
      if (estArea === undefined) {
        const bgAt = reg.bg && reg.bg[bestRegPos] !== undefined ? reg.bg[bestRegPos] : Math.min(...blk.y);
        const hPeak = Math.max(50, (blk.y[bestI] || bgAt) - bgAt);
        estArea = +(hPeak * fwhmVal * 1.15).toFixed(1);
      }
    }
    const id = `c${compCounter++}`;
    const comp = {
      id,
      name: o.name || `Peak ${blk.components.length + 1}`,
      lineshape: o.lineshape || 'GL(30)',
      area: estArea,
      pos: defaultPos,
      fwhm: fwhmVal,
      rsf: o.rsf || reg.rsf || 1.0,
      pos_min: o.pos_min ?? null,
      pos_max: o.pos_max ?? null,
      fwhm_min: o.fwhm_min ?? 0.3,
      fwhm_max: o.fwhm_max ?? 4.0,
      area_min: o.area_min ?? 0,
      area_max: o.area_max ?? null,
      fix_area: false,
      fix_pos: false,
      fix_fwhm: false,
      constraints: o.constraints || {}
    };
    blk.components.push(comp);
    state.activeCompIdx = blk.components.length - 1;
    await ensureComponentCurves(blk);
    renderAll();
    return comp;
  }

  async function ensureComponentCurves(blk, regionIdx = state.activeRegionIdx) {
    if (!blk || !blk.components || !blk.components.length) {
      if (blk) blk.fitResult = null;
      return;
    }
    if (!blk.regions || !blk.regions.length) await addDefaultRegion();
    const rIdx = Math.min(regionIdx, blk.regions.length - 1);
    const reg = blk.regions[rIdx];
    if (!reg) return;
    if (!reg.bg || !reg.indices) await recomputeRegionBg(blk, rIdx);
    blk.fitResult = await api('/api/fit', {
      x_be: blk.x_be,
      y: blk.y,
      bg: reg.bg,
      region_indices: reg.indices,
      components: blk.components,
      evaluate_only: true
    });
    blk.fitResult.components.forEach((fc, i) => {
      if (blk.components[i]) {
        blk.components[i].area = +fc.area.toFixed(2);
        blk.components[i].pos = +fc.pos.toFixed(3);
        blk.components[i].fwhm = +fc.fwhm.toFixed(3);
        blk.components[i].pct_area = fc.pct_area;
      }
    });
  }

  async function addDoublet(opts) {
    const o = opts || {};
    const p1 = await addPeak({
      name: o.name1 || 'Peak A (j+)',
      pos: o.pos,
      fwhm: o.fwhm || 1.2,
      lineshape: o.lineshape || 'GL(30)',
      rsf: o.rsf
    });
    if (!p1) return;
    const delta = o.delta ?? 3.13;
    const ratio = o.ratio ?? 0.667;
    await addPeak({
      name: o.name2 || 'Peak B (j-)',
      pos: +(p1.pos + delta).toFixed(3),
      fwhm: p1.fwhm,
      area: +(p1.area * ratio).toFixed(2),
      lineshape: p1.lineshape,
      rsf: p1.rsf,
      constraints: {
        pos_ref: { ref_id: p1.id, offset: delta },
        area_ref: { ref_id: p1.id, ratio },
        fwhm_ref: { ref_id: p1.id, ratio: 1.0 }
      }
    });
  }

  async function runFit() {
    const blk = activeBlock();
    if (!blk || !blk.components.length) return toast('Add components first', true);
    const reg = await ensureActiveRegion(blk);
    if (!reg.bg || !reg.indices) await recomputeRegionBg(blk, state.activeRegionIdx);

    const res = await api('/api/fit', {
      x_be: blk.x_be,
      y: blk.y,
      bg: reg.bg,
      region_indices: reg.indices,
      components: blk.components
    });
    blk.fitResult = res;
    res.components.forEach((fc, i) => {
      if (blk.components[i]) {
        blk.components[i].area = +fc.area.toFixed(2);
        blk.components[i].pos = +fc.pos.toFixed(3);
        blk.components[i].fwhm = +fc.fwhm.toFixed(3);
        blk.components[i].pct_area = fc.pct_area;
        blk.components[i].errors = fc.errors;
      }
    });
    $('#fitMetrics').textContent = `R²=${res.r2.toFixed(5)} · Red.χ²=${res.reduced_chi2.toFixed(2)} · Res.STD=${res.residual_std.toFixed(2)}`;
    renderAll();
    toast('Fit converged');
  }

  const PARAM_CARDS = [
    { key: 'pos', label: 'Position (eV)', step: '0.01', linkKey: 'pos_ref', linkField: 'offset', linkLabel: '+Δ eV', decimals: 3 },
    { key: 'fwhm', label: 'FWHM (eV)', step: '0.01', linkKey: 'fwhm_ref', linkField: 'ratio', linkLabel: '× Ratio', decimals: 3 },
    { key: 'area', label: 'Area (cts·eV)', step: '10', linkKey: 'area_ref', linkField: 'ratio', linkLabel: '× Ratio', decimals: 1 }
  ];

  function _constraintSummary(c, comps) {
    const idName = (id) => {
      const m = comps.find((x) => x.id === id);
      return m ? m.name.slice(0, 10) : id;
    };
    const badges = [];
    const cons = c.constraints || {};
    if (c.fix_pos) badges.push('<span class="cbadge fix">P:fix</span>');
    else if (cons.pos_ref && cons.pos_ref.ref_id) badges.push(`<span class="cbadge">P=${esc(idName(cons.pos_ref.ref_id))}${(cons.pos_ref.offset ?? 0) >= 0 ? '+' : ''}${cons.pos_ref.offset ?? 0}</span>`);
    else if (c.pos_min != null || c.pos_max != null) badges.push(`<span class="cbadge bnd">P[${c.pos_min ?? ''}..${c.pos_max ?? ''}]</span>`);

    if (c.fix_fwhm) badges.push('<span class="cbadge fix">W:fix</span>');
    else if (cons.fwhm_ref && cons.fwhm_ref.ref_id) badges.push(`<span class="cbadge">W=${esc(idName(cons.fwhm_ref.ref_id))}×${cons.fwhm_ref.ratio ?? 1}</span>`);
    else if (c.fwhm_min != null || c.fwhm_max != null) badges.push(`<span class="cbadge bnd">W[${c.fwhm_min ?? ''}..${c.fwhm_max ?? ''}]</span>`);

    if (c.fix_area) badges.push('<span class="cbadge fix">A:fix</span>');
    else if (cons.area_ref && cons.area_ref.ref_id) badges.push(`<span class="cbadge">A=${esc(idName(cons.area_ref.ref_id))}×${cons.area_ref.ratio ?? 1}</span>`);
    return badges.length ? badges.join('') : '<span class="muted">free</span>';
  }

  function renderCompDetail() {
    const blk = activeBlock();
    const wrap = $('#compDetailWrap');
    if (!blk || !blk.components.length) {
      wrap.innerHTML = '<div class="muted" style="padding:12px">Select or add a component to edit FWHM, Position &amp; Area bounds and constraints.<br><br>Tip: Drag peak apex handles on the plot to adjust Pos/Area, or drag the white half-height handles to resize FWHM.</div>';
      return;
    }
    state.activeCompIdx = Math.max(0, Math.min(state.activeCompIdx, blk.components.length - 1));
    const idx = state.activeCompIdx;
    const c = blk.components[idx];
    const col = COMP_PALETTE[(idx + 1) % COMP_PALETTE.length];
    const idOpts = (curId) => [['', '(free / independent)'], ...blk.components.filter((x) => x.id !== c.id).map((x) => [x.id, x.name])]
      .map(([v, l]) => `<option value="${esc(v)}"${v === (curId || '') ? ' selected' : ''}>${esc(l)}</option>`).join('');

    const cardsHtml = PARAM_CARDS.map((p) => {
      const linkObj = (c.constraints && c.constraints[p.linkKey]) || {};
      const errVal = c.errors && c.errors[p.key] != null ? `±${c.errors[p.key].toFixed(p.decimals)}` : '';
      const quickHtml = p.key === 'pos'
        ? `<button class="mini" data-qbnd="${idx}:pos:0.5">±0.5</button><button class="mini" data-qbnd="${idx}:pos:1.5">±1.5</button><button class="mini" data-qbnd="${idx}:pos:clr">Unbnd</button>`
        : p.key === 'fwhm'
        ? `<button class="mini" data-qbnd="${idx}:fwhm:0.5-2.5">0.5–2.5</button><button class="mini" data-qbnd="${idx}:fwhm:0.8-2.0">0.8–2.0</button><button class="mini" data-qbnd="${idx}:fwhm:clr">Unbnd</button>`
        : `<button class="mini" data-qbnd="${idx}:area:0.5">×½(p)</button><button class="mini" data-qbnd="${idx}:area:0.667">×⅔(d)</button><button class="mini" data-qbnd="${idx}:area:0.75">×¾(f)</button>`;

      return `<div class="param-card">
        <div class="param-hdr">
          <span>${p.label}</span>
          <label class="chk"><input type="checkbox" data-comp="${idx}:fix_${p.key}" ${c[`fix_${p.key}`] ? 'checked' : ''}> Fix</label>
        </div>
        <div class="param-row">
          <input type="number" step="${p.step}" data-comp="${idx}:${p.key}" value="${c[p.key]}">
          <span class="err-txt">${errVal}</span>
        </div>
        <div class="param-row">
          <span>Min</span><input type="number" step="${p.step}" placeholder="auto" data-comp="${idx}:${p.key}_min" value="${c[`${p.key}_min`] ?? ''}">
          <span>Max</span><input type="number" step="${p.step}" placeholder="auto" data-comp="${idx}:${p.key}_max" value="${c[`${p.key}_max`] ?? ''}">
        </div>
        <div class="param-row">
          <span>Link</span>
          <select data-clink="${idx}:${p.linkKey}:ref_id">${idOpts(linkObj.ref_id)}</select>
        </div>
        <div class="param-row">
          <span>${p.linkLabel}</span>
          <input type="number" step="0.01" data-clink="${idx}:${p.linkKey}:${p.linkField}" value="${linkObj[p.linkField] ?? (p.linkField === 'offset' ? 0 : 1)}">
        </div>
        <div class="param-row" style="flex-wrap:wrap">${quickHtml}</div>
      </div>`;
    }).join('');

    const pctTxt = c.pct_area != null ? ` (${c.pct_area.toFixed(1)}% env)` : '';
    wrap.innerHTML = `
      <div class="cd-head">
        <span class="cd-title"><span class="cdot" style="background:${col}"></span>#${idx + 1}: ${esc(c.name)}${pctTxt}</span>
        <label class="param-row">Shape
          <input type="text" data-comp="${idx}:lineshape" value="${esc(c.lineshape)}" style="width:105px" title="e.g. GL(30), SGL(40), Voigt(30), LA(1.5,2.4,60), LF(1.5,2.4,50,60), DS(0.15)">
        </label>
        <select data-comp="${idx}:lineshape" title="Quick lineshape presets">
          <option value="">Presets…</option>
          ${LINESHAPES.map((s) => `<option value="${esc(s)}"${s === c.lineshape ? ' selected' : ''}>${esc(s)}</option>`).join('')}
        </select>
        <label class="param-row">RSF <input type="number" step="0.01" min="0.01" data-comp="${idx}:rsf" value="${c.rsf ?? 1}" style="width:58px"></label>
      </div>
      <div class="param-grid">${cardsHtml}</div>
    `;
  }

  function renderCompsTable() {
    const blk = activeBlock();
    const wrap = $('#compsTableWrap');
    if (!blk || !blk.components.length) {
      wrap.innerHTML = '<div class="muted" style="padding:12px">No components defined. Click "+ Add Peak", "+ Add Doublet", "+ C 1s States", or pick a state in Oxides &amp; Compounds DB.</div>';
      $('#fitMetrics').textContent = '';
      renderCompDetail();
      return;
    }
    state.activeCompIdx = Math.max(0, Math.min(state.activeCompIdx, blk.components.length - 1));
    const totalArea = blk.components.reduce((acc, x) => acc + (Number(x.area) || 0), 0) || 1;

    wrap.innerHTML = `<table>
      <tr><th>#</th><th>Name</th><th>Shape</th><th>Pos (eV)</th><th>FWHM</th><th>Area</th><th>%</th><th>Constraints</th><th>Actions</th></tr>
      ${blk.components.map((c, i) => {
        const col = COMP_PALETTE[(i + 1) % COMP_PALETTE.length];
        const pct = c.pct_area != null ? c.pct_area : (100 * (Number(c.area) || 0) / totalArea);
        return `<tr class="${i === state.activeCompIdx ? 'sel-row' : ''}" data-compsel="${i}">
          <td><span class="cdot" style="background:${col}"></span> ${i + 1}</td>
          <td><input type="text" class="wide" data-comp="${i}:name" value="${esc(c.name)}"></td>
          <td><input type="text" data-comp="${i}:lineshape" value="${esc(c.lineshape)}" style="width:82px"></td>
          <td><input type="number" step="0.01" data-comp="${i}:pos" value="${c.pos}"></td>
          <td><input type="number" step="0.01" min="0.1" data-comp="${i}:fwhm" value="${c.fwhm}"></td>
          <td><input type="number" step="10" min="0" data-comp="${i}:area" value="${c.area}"></td>
          <td class="mono">${pct.toFixed(1)}%</td>
          <td>${_constraintSummary(c, blk.components)}</td>
          <td>
            <button class="mini" data-compcal="${i}" title="Calibrate BE using ${c.pos.toFixed(2)} eV">Cal</button>
            <button class="mini danger" data-compdel="${i}">✕</button>
          </td>
        </tr>`;
      }).join('')}
    </table>`;
    renderCompDetail();
  }

  /* ---------- Quantification ---------- */
  async function runQuant() {
    const mode = $('#quantMode').value;
    const src = $('#quantSource').value;
    const useEAL = $('#chkEAL').checked;
    const items = [];
    let hv = 1486.6;

    if (mode === 'regions') {
      state.blocks.forEach((b) => {
        hv = b.hv || hv;
        (b.regions || []).forEach((r) => {
          items.push({
            name: `${b.name} — ${r.name}`,
            element: b.element || '',
            orbital: b.transition || '',
            pos: 0.5 * (r.e_start + r.e_end),
            area: r.area || 0,
            rsf: r.rsf || 1.0,
            atomic_mass: r.atomic_mass || 0
          });
        });
      });
    } else {
      const blk = activeBlock();
      if (blk) {
        hv = blk.hv || hv;
        (blk.components || []).forEach((c) => {
          items.push({
            name: c.name,
            element: blk.element || '',
            orbital: blk.transition || '',
            pos: c.pos,
            area: c.area,
            rsf: c.rsf || 1.0,
            atomic_mass: 0
          });
        });
      }
    }

    const wrap = $('#quantTableWrap');
    if (!items.length) {
      wrap.innerHTML = '<div class="muted" style="padding:12px">Define regions or components to compute Atomic % quantification.</div>';
      return;
    }
    const q = await api('/api/quantify', { items, hv, use_eal: useEAL, eal_exponent: -0.6 });
    state.lastQuant = q.rows;
    wrap.innerHTML = `<table>
      <tr><th>Name</th><th>BE (eV)</th><th>Area</th><th>RSF (${src})</th><th>EAL Factor</th><th>Corrected Area</th><th>Atomic %</th><th>Weight %</th></tr>
      ${q.rows.map((r) => `<tr>
        <td>${esc(r.name)}</td>
        <td class="mono">${r.pos.toFixed(2)}</td>
        <td class="mono">${r.area.toFixed(1)}</td>
        <td class="mono">${r.rsf.toFixed(3)}</td>
        <td class="mono">${r.eal.toFixed(3)}</td>
        <td class="mono">${r.corrected_area.toFixed(1)}</td>
        <td class="mono" style="color:var(--ok-text);font-weight:700">${r.at_pct.toFixed(2)}%</td>
        <td class="mono">${r.wt_pct > 0 ? r.wt_pct.toFixed(2) + '%' : '—'}</td>
      </tr>`).join('')}
    </table>`;
  }

  /* ---------- Oxides & Compounds DB ---------- */
  async function refreshDatabase() {
    const q = $('#dbQuery').value;
    const cat = $('#dbCategory').value;
    const be = $('#dbBe').value;
    const tol = $('#dbTol').value || '1.5';
    const url = `/api/database?q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}&be=${encodeURIComponent(be)}&tol=${encodeURIComponent(tol)}&source=${state.quantSource}`;
    const res = await api(url);
    state.dbItems = res.compounds || [];
    $('#dbCount').textContent = `${state.dbItems.length} of ${res.compound_total} compounds (${res.element_total} orbital lines)`;
    renderDbTable();
  }

  function renderDbTable() {
    const wrap = $('#dbTableWrap');
    if (!state.dbItems.length) {
      wrap.innerHTML = '<div class="muted" style="padding:12px">No matching compounds in database. Try widening the BE tolerance or clearing filters.</div>';
      return;
    }
    wrap.innerHTML = `<table>
      <tr><th>Compound</th><th>Formula</th><th>Cat.</th><th>State</th><th>Orbital</th><th>BE (eV)</th><th>Range</th><th>ΔSO</th><th>O 1s</th><th>Auger α'</th><th>Actions</th><th>Notes / Satellites</th></tr>
      ${state.dbItems.map((d, i) => `<tr>
        <td><b>${esc(d.compound)}</b></td>
        <td class="mono">${esc(d.formula)}</td>
        <td><span class="badge-cat cat-${esc(d.category)}">${esc(d.category)}</span></td>
        <td class="mono">${esc(d.oxidation_state)}</td>
        <td class="mono">${esc(d.element)} ${esc(d.orbital)}</td>
        <td class="mono" style="color:var(--tab-active);font-weight:700">${d.be.toFixed(2)}</td>
        <td class="mono">${d.be_range[0]}–${d.be_range[1]}</td>
        <td class="mono">${d.spin_orbit_delta ?? '—'}</td>
        <td class="mono">${d.o1s_be ?? '—'}</td>
        <td class="mono">${d.auger_param ?? '—'}</td>
        <td>
          <button class="mini" data-dbmark="${i}" title="Mark BE reference line on plot">Mark</button>
          <button class="mini primary" data-dbadd="${i}" title="Add peak or doublet to active spectrum">+ Fit</button>
        </td>
        <td class="hint" title="${esc(d.satellite || '')} ${esc(d.notes || '')}">${esc([d.satellite, d.notes].filter(Boolean).join(' · ').slice(0, 72))}</td>
      </tr>`).join('')}
    </table>`;
  }

  function renderAll() {
    renderBlocks();
    renderRegionsTable();
    renderCompsTable();
    renderPlot();
  }

  /* ---------- Importing & Exporting ---------- */
  async function loadImported(res, skipPost) {
    if (!res.blocks || !res.blocks.length) return toast('No blocks found in file', true);
    const startIdx = state.blocks.length;
    res.blocks.forEach((b, k) => {
      b.raw_y = b.y.slice();
      b.raw_x_be = b.x_be.slice();
      b.regions = b.regions || [];
      b.components = (b.components || []).map((c) => Object.assign({ id: `c${compCounter++}`, fwhm: 1.2, area: 1000, pos: 285, lineshape: 'GL(30)', constraints: {} }, c));
      state.blocks.push(b);
      state.checked.add(startIdx + k);
    });
    state.activeIdx = startIdx;
    state.activeRegionIdx = 0;
    if (skipPost) return;

    plotter.resetZoom();
    const blk = activeBlock();
    for (let i = 0; i < (blk.regions || []).length; i++) {
      await recomputeRegionBg(blk, i);
    }
    if (blk.components && blk.components.length) await ensureComponentCurves(blk, 0);
    renderAll();
    runQuant();
    toast(`Loaded ${res.blocks.length} block(s) (${res.format})`);
  }

  async function fileToBase64(file) {
    const buf = await file.arrayBuffer();
    const bytes = new Uint8Array(buf);
    const chunks = [];
    const step = 0x8000;
    for (let i = 0; i < bytes.length; i += step) {
      chunks.push(String.fromCharCode.apply(null, bytes.subarray(i, i + step)));
    }
    return btoa(chunks.join(''));
  }

  async function importFileList(fileList) {
    const files = Array.from(fileList || []);
    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      try {
        const data_b64 = await fileToBase64(f);
        const res = await api('/api/import', { filename: f.name, data_b64 });
        await loadImported(res, i < files.length - 1);
      } catch (err) { toast(err.message, true); }
    }
  }

  function downloadBytesBase64(filename, b64, mime) {
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    const blob = new Blob([arr], { type: mime || 'application/octet-stream' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function downloadText(filename, text, mime) {
    const blob = new Blob([text], { type: mime || 'text/plain' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  /* ---------- Event Binding ---------- */
  const plotter = new XPSPlot($('#xpsCanvas'), {
    onHover(xv, yv, axisLabel) {
      $('#plotCursor').textContent = `${axisLabel}: ${xv.toFixed(2)} eV  |  Intensity: ${yv.toFixed(1)}`;
    },
    onPickBE(be) {
      $('#calMeasured').value = be.toFixed(2);
      $('#dbBe').value = be.toFixed(2);
      refreshDatabase();
    },
    onSelectComponent(idx) {
      state.activeCompIdx = idx;
      renderCompsTable();
    },
    async onComponentDrag(idx, patch, commit) {
      const blk = activeBlock();
      const c = blk && blk.components[idx];
      if (!c) return;
      if (patch) Object.assign(c, patch);
      if (commit || !this._dragEvalBusy) {
        this._dragEvalBusy = true;
        try {
          await ensureComponentCurves(blk);
          renderCompsTable();
          renderPlot();
        } finally {
          this._dragEvalBusy = false;
        }
      }
    },
    async onRegionMoved(regIdx) {
      const blk = activeBlock();
      if (blk) {
        await recomputeRegionBg(blk, regIdx);
        renderRegionsTable();
        renderPlot();
      }
    }
  });

  function showTab(name) {
    document.querySelectorAll('#inspectorTabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
    document.querySelectorAll('.tab-pane').forEach((p) => { p.hidden = p.id !== `tab-${name}`; });
    if (name === 'quant') runQuant();
    if (name === 'database') refreshDatabase();
  }

  /* ---------- Charge Calibration (C 1s / Reference) ---------- */
  function findC1sBlockIdx() {
    let idx = state.blocks.findIndex((b) => String(b.element || '').trim().toLowerCase() === 'c' && String(b.transition || '').trim().toLowerCase() === '1s');
    if (idx >= 0) return idx;
    idx = state.blocks.findIndex((b) => /\bc\s*1s\b/i.test(b.name || ''));
    if (idx >= 0) return idx;
    return state.blocks.findIndex((b) => {
      const lo = Math.min(...b.x_be), hi = Math.max(...b.x_be);
      return lo <= 284.5 && hi >= 286.0;
    });
  }

  async function applyChargeShiftForBlock(b, shift) {
    const out = await api('/api/process', { x_be: b.x_be, y: b.y, op: 'calibrate', params: { shift } });
    b.x_be = out.x_be;
    b.x_ke = b.x_be.map((v) => b.hv - v);
    b.charge_shift = (b.charge_shift || 0) + shift;
    (b.regions || []).forEach((r) => {
      r.e_start = +(r.e_start + shift).toFixed(3);
      r.e_end = +(r.e_end + shift).toFixed(3);
      if (r.x) r.x = r.x.map((v) => v + shift);
    });
    (b.components || []).forEach((c) => { c.pos = +(c.pos + shift).toFixed(3); });
    if (b.fitResult) {
      if (b.fitResult.x) b.fitResult.x = b.fitResult.x.map((v) => v + shift);
      (b.fitResult.components || []).forEach((c) => { c.pos += shift; });
    }
  }

  async function applyChargeShift(shift, applyAll) {
    const targets = applyAll ? state.blocks : [activeBlock()].filter(Boolean);
    if (!targets.length) return toast('No spectrum loaded', true);
    for (const b of targets) await applyChargeShiftForBlock(b, shift);
    plotter.resetZoom();
    renderAll();
    runQuant();
    const st = $('#calStatus');
    if (st) st.textContent = `Applied ${shift >= 0 ? '+' : ''}${shift.toFixed(3)} eV to ${targets.length} block(s).`;
    toast(`Shifted binding energy by ${shift >= 0 ? '+' : ''}${shift.toFixed(3)} eV (${targets.length} block(s))`);
  }

  async function detectC1sAndCalibrate(autoApply) {
    if (!state.blocks.length) return toast('Load a spectrum first', true);
    const cIdx = findC1sBlockIdx();
    if (cIdx < 0) {
      const msg = 'No C 1s block (280–298 eV) found. Load a C 1s scan or click a peak on the plot.';
      const st = $('#calStatus');
      if (st) st.textContent = msg;
      return toast(msg, true);
    }
    const cBlk = state.blocks[cIdx];
    const targetBe = +($('#calTarget').value || 284.8);
    // Prefer a fitted C-C / C 1s component if present, else detect dominant peak in 280–298 eV
    const fittedCC = (cBlk.components || []).find((c) => /c-c|c\s*1s|advent/i.test(c.name || ''));
    let measured, shift;
    if (fittedCC && cBlk.fitResult) {
      measured = fittedCC.pos;
      shift = targetBe - measured;
    } else {
      const res = await api('/api/process', {
        x_be: cBlk.x_be,
        y: cBlk.y,
        op: 'detect_peak',
        params: { be_min: 280.0, be_max: 298.0, target_be: targetBe }
      });
      measured = res.measured_be;
      shift = res.shift;
    }
    $('#calMeasured').value = measured.toFixed(3);
    const msg = `Detected C 1s peak at ${measured.toFixed(3)} eV in "${cBlk.name}" (shift ${shift >= 0 ? '+' : ''}${shift.toFixed(3)} eV to ${targetBe.toFixed(2)} eV).`;
    const st = $('#calStatus');
    if (st) st.textContent = msg;
    if (autoApply) {
      await applyChargeShift(shift, $('#calAllBlocks').checked);
    } else {
      state.activeIdx = cIdx;
      plotter.resetZoom();
      renderAll();
      toast(`Found C 1s peak at ${measured.toFixed(3)} eV`);
    }
  }

  function bind() {
    $('#inspectorTabs').addEventListener('click', (e) => {
      if (e.target.dataset.tab) showTab(e.target.dataset.tab);
    });

    $('#btnOpen').addEventListener('click', () => $('#fileInput').click());
    $('#fileInput').addEventListener('change', async (e) => {
      await importFileList(e.target.files);
      e.target.value = '';
    });

    $('#btnOpenPath').addEventListener('click', async () => {
      const p = prompt('Enter full file path to .vgd, .vgp, .vms, .avg, .spe, .txt, or .xy file:');
      if (!p) return;
      try { await loadImported(await api('/api/import', { path: p.trim() })); }
      catch (err) { toast(err.message, true); }
    });

    $('#demoSelect').addEventListener('change', async (e) => {
      const v = e.target.value;
      if (!v) return;
      e.target.value = '';
      try { await loadImported(await api(`/api/demo?name=${encodeURIComponent(v)}`)); }
      catch (err) { toast(err.message, true); }
    });

    document.addEventListener('dragover', (e) => e.preventDefault());
    document.addEventListener('drop', async (e) => {
      e.preventDefault();
      await importFileList(e.dataTransfer.files);
    });

    $('#chkReverseBE').addEventListener('change', (e) => { state.reverseBE = e.target.checked; renderPlot(); });
    $('#chkKE').addEventListener('change', (e) => { state.useKE = e.target.checked; plotter.resetZoom(); });
    $('#chkResidual').addEventListener('change', (e) => { state.showResidual = e.target.checked; renderPlot(); });
    $('#chkOverlay').addEventListener('change', (e) => { state.overlayChecked = e.target.checked; renderPlot(); });
    $('#btnResetZoom').addEventListener('click', () => plotter.resetZoom());
    $('#btnTheme').addEventListener('click', () => applyTheme(state.theme === 'light' ? 'dark' : 'light'));

    $('#blockList').addEventListener('click', async (e) => {
      if (e.target.dataset.chk !== undefined) {
        const idx = +e.target.dataset.chk;
        if (e.target.checked) state.checked.add(idx); else state.checked.delete(idx);
        renderPlot();
        return;
      }
      const item = e.target.closest('.block-item');
      if (item) {
        state.activeIdx = +item.dataset.idx;
        state.activeRegionIdx = 0;
        plotter.resetZoom();
        const blk = activeBlock();
        for (let i = 0; i < (blk.regions || []).length; i++) {
          if (!blk.regions[i].bg) await recomputeRegionBg(blk, i);
        }
        if (blk.components && blk.components.length && !blk.fitResult) await ensureComponentCurves(blk, 0);
        renderAll();
      }
    });

    $('#btnDelBlock').addEventListener('click', () => {
      if (state.activeIdx < 0) return;
      state.blocks.splice(state.activeIdx, 1);
      state.checked.clear();
      state.blocks.forEach((_, i) => state.checked.add(i));
      state.activeIdx = state.blocks.length ? Math.min(state.activeIdx, state.blocks.length - 1) : -1;
      plotter.resetZoom();
      renderAll();
    });

    // Regions
    $('#btnAddRegion').addEventListener('click', () => addDefaultRegion().catch((e) => toast(e.message, true)));
    $('#btnClearRegions').addEventListener('click', () => {
      const blk = activeBlock();
      if (blk) { blk.regions = []; blk.fitResult = null; renderAll(); }
    });
    $('#regionsTableWrap').addEventListener('change', async (e) => {
      const blk = activeBlock();
      if (!blk) return;
      if (e.target.dataset.regsel !== undefined) {
        state.activeRegionIdx = +e.target.dataset.regsel;
        renderPlot();
        return;
      }
      if (e.target.dataset.reg) {
        const [idxS, key] = e.target.dataset.reg.split(':');
        const idx = +idxS;
        const reg = blk.regions[idx];
        reg[key] = ['e_start', 'e_end', 'avg_width', 'rsf'].includes(key) ? +e.target.value : e.target.value;
        try { await recomputeRegionBg(blk, idx); renderAll(); } catch (err) { toast(err.message, true); }
      }
    });
    $('#regionsTableWrap').addEventListener('click', (e) => {
      if (e.target.dataset.regdel !== undefined) {
        const blk = activeBlock();
        if (!blk) return;
        blk.regions.splice(+e.target.dataset.regdel, 1);
        state.activeRegionIdx = 0;
        renderAll();
      }
    });

    // Components
    $('#btnAddComp').addEventListener('click', () => addPeak().catch((e) => toast(e.message, true)));
    $('#btnAddDoublet').addEventListener('click', () => addDoublet().catch((e) => toast(e.message, true)));
    $('#btnAddC1sStates').addEventListener('click', async () => {
      try {
        const blk = activeBlock();
        if (!blk) return toast('Load a spectrum first', true);
        let basePos = 284.8;
        try {
          const det = await api('/api/process', { x_be: blk.x_be, y: blk.y, op: 'detect_peak', params: { be_min: 280.0, be_max: 298.0, target_be: 284.8 } });
          basePos = +det.measured_be.toFixed(2);
        } catch (_) {}
        const c0 = await addPeak({ name: 'C-C / C-H', pos: basePos, fwhm: 1.2, lineshape: 'GL(30)' });
        if (!c0) return;
        for (const [label, delta, frac] of [['C-O / C-OH', 1.5, 0.25], ['C=O', 3.0, 0.12], ['O-C=O', 4.1, 0.15]]) {
          await addPeak({
            name: label,
            pos: +(basePos + delta).toFixed(2),
            fwhm: c0.fwhm,
            area: +(c0.area * frac).toFixed(1),
            lineshape: 'GL(30)',
            constraints: { pos_ref: { ref_id: c0.id, offset: delta }, fwhm_ref: { ref_id: c0.id, ratio: 1.0 } }
          });
        }
        toast(`Added C 1s chemical-state envelope anchored at ${basePos.toFixed(2)} eV`);
      } catch (err) { toast(err.message, true); }
    });
    $('#btnDupComp').addEventListener('click', async () => {
      const blk = activeBlock();
      if (!blk || !blk.components.length) return toast('No component selected', true);
      const src = blk.components[state.activeCompIdx] || blk.components[0];
      const copy = JSON.parse(JSON.stringify(src));
      copy.id = `c${compCounter++}`;
      copy.name = `${src.name} copy`;
      copy.pos = +(src.pos + 1.0).toFixed(2);
      copy.errors = null;
      blk.components.push(copy);
      state.activeCompIdx = blk.components.length - 1;
      await ensureComponentCurves(blk);
      renderAll();
    });
    $('#btnLockAllFwhm').addEventListener('click', async () => {
      const blk = activeBlock();
      if (!blk || blk.components.length < 2) return toast('Need at least 2 components', true);
      const ref = blk.components[0];
      for (let i = 1; i < blk.components.length; i++) {
        const c = blk.components[i];
        c.fix_fwhm = false;
        c.fwhm = ref.fwhm;
        c.constraints = c.constraints || {};
        c.constraints.fwhm_ref = { ref_id: ref.id, ratio: 1.0 };
      }
      await ensureComponentCurves(blk);
      renderAll();
      toast(`Linked all FWHM to ${ref.name} (×1.0)`);
    });
    $('#btnFit').addEventListener('click', () => runFit().catch((e) => toast(e.message, true)));
    $('#btnClearComps').addEventListener('click', () => {
      const blk = activeBlock();
      if (blk) { blk.components = []; blk.fitResult = null; state.activeCompIdx = 0; renderAll(); }
    });

    async function handleCompInputChange(e) {
      const blk = activeBlock();
      if (!blk) return;
      if (e.target.dataset.comp) {
        const [idxS, key] = e.target.dataset.comp.split(':');
        const c = blk.components[+idxS];
        if (!c || (key === 'lineshape' && !e.target.value)) return;
        const isBound = key.endsWith('_min') || key.endsWith('_max');
        c[key] = e.target.type === 'checkbox'
          ? e.target.checked
          : (e.target.type === 'number' ? (e.target.value === '' && isBound ? null : +e.target.value) : e.target.value);
        await ensureComponentCurves(blk);
        renderCompsTable();
        renderPlot();
      } else if (e.target.dataset.clink) {
        const [idxS, group, field] = e.target.dataset.clink.split(':');
        const c = blk.components[+idxS];
        if (!c) return;
        c.constraints = c.constraints || {};
        c.constraints[group] = c.constraints[group] || {};
        c.constraints[group][field] = field === 'ref_id' ? e.target.value : +e.target.value;
        if (!c.constraints[group].ref_id) delete c.constraints[group];
        else if (field === 'ref_id' && c.constraints[group].offset === undefined && c.constraints[group].ratio === undefined) {
          if (group === 'pos_ref') c.constraints[group].offset = 1.5;
          else c.constraints[group].ratio = 1.0;
        }
        await ensureComponentCurves(blk);
        renderCompsTable();
        renderPlot();
      }
    }

    $('#compsTableWrap').addEventListener('change', (e) => handleCompInputChange(e).catch((err) => toast(err.message, true)));
    $('#compDetailWrap').addEventListener('change', (e) => handleCompInputChange(e).catch((err) => toast(err.message, true)));
    $('#compDetailWrap').addEventListener('click', async (e) => {
      if (!e.target.dataset.qbnd) return;
      const blk = activeBlock();
      if (!blk) return;
      const [idxS, kind, mode] = e.target.dataset.qbnd.split(':');
      const c = blk.components[+idxS];
      if (!c) return;
      if (kind === 'pos') {
        if (mode === 'clr') { c.pos_min = null; c.pos_max = null; }
        else { const d = +mode; c.pos_min = +(c.pos - d).toFixed(2); c.pos_max = +(c.pos + d).toFixed(2); }
      } else if (kind === 'fwhm') {
        if (mode === 'clr') { c.fwhm_min = null; c.fwhm_max = null; }
        else { const [lo, hi] = mode.split('-').map(Number); c.fwhm_min = lo; c.fwhm_max = hi; }
      } else if (kind === 'area') {
        const ref = blk.components.find((x, j) => j !== +idxS) || blk.components[0];
        if (ref && ref.id !== c.id) {
          c.constraints = c.constraints || {};
          c.constraints.area_ref = { ref_id: ref.id, ratio: +mode };
        }
      }
      await ensureComponentCurves(blk);
      renderCompsTable();
      renderPlot();
    });

    $('#compsTableWrap').addEventListener('click', async (e) => {
      const blk = activeBlock();
      if (!blk) return;
      if (e.target.dataset.compcal !== undefined) {
        const c = blk.components[+e.target.dataset.compcal];
        if (!c) return;
        $('#calMeasured').value = c.pos.toFixed(3);
        const shift = +$('#calTarget').value - c.pos;
        await applyChargeShift(shift, $('#calAllBlocks').checked);
      } else if (e.target.dataset.compdel !== undefined) {
        const delIdx = +e.target.dataset.compdel;
        const delId = blk.components[delIdx]?.id;
        blk.components.splice(delIdx, 1);
        // Clean dangling constraints pointing to deleted component
        blk.components.forEach((c) => {
          if (!c.constraints) return;
          for (const k of ['pos_ref', 'fwhm_ref', 'area_ref']) {
            if (c.constraints[k] && c.constraints[k].ref_id === delId) delete c.constraints[k];
          }
        });
        state.activeCompIdx = Math.max(0, Math.min(state.activeCompIdx, blk.components.length - 1));
        await ensureComponentCurves(blk);
        renderAll();
      } else {
        const row = e.target.closest('tr[data-compsel]');
        if (row && +row.dataset.compsel !== state.activeCompIdx) {
          state.activeCompIdx = +row.dataset.compsel;
          if (e.target.matches('input, select')) {
            document.querySelectorAll('#compsTableWrap tr[data-compsel]').forEach((tr) => tr.classList.toggle('sel-row', +tr.dataset.compsel === state.activeCompIdx));
            renderCompDetail();
          } else {
            renderCompsTable();
          }
          renderPlot();
        }
      }
    });

    // Quantification
    $('#btnRefreshQuant').addEventListener('click', () => runQuant().catch((e) => toast(e.message, true)));
    $('#quantSource').addEventListener('change', (e) => { state.quantSource = e.target.value; runQuant(); });
    $('#btnExportQuant').addEventListener('click', () => {
      if (!state.lastQuant || !state.lastQuant.length) return toast('No quantification rows', true);
      const rows = ['Name,BE,Area,RSF,EAL,CorrectedArea,AtomicPct,WeightPct'];
      state.lastQuant.forEach((r) => rows.push(`"${r.name}",${r.pos},${r.area},${r.rsf},${r.eal},${r.corrected_area},${r.at_pct},${r.wt_pct}`));
      downloadText('xpsplot-quantification.csv', rows.join('\n'), 'text/csv');
    });

    // Processing & PCA
    $('#calPreset').addEventListener('change', (e) => { $('#calTarget').value = e.target.value; });
    $('#btnQuickCalC1s').addEventListener('click', () => detectC1sAndCalibrate(true).catch((e) => toast(e.message, true)));
    $('#btnDetectC1s').addEventListener('click', () => detectC1sAndCalibrate(false).catch((e) => toast(e.message, true)));
    $('#btnCalibrate').addEventListener('click', () => {
      const shift = +$('#calTarget').value - +$('#calMeasured').value;
      applyChargeShift(shift, $('#calAllBlocks').checked).catch((e) => toast(e.message, true));
    });
    $('#btnResetCal').addEventListener('click', async () => {
      const targets = $('#calAllBlocks').checked ? state.blocks : [activeBlock()].filter(Boolean);
      const anyShifted = targets.some((b) => Math.abs(b.charge_shift || 0) > 1e-4);
      if (!anyShifted) return toast('No charge shift applied yet');
      try {
        for (const b of targets) {
          if (b.charge_shift) {
            await applyChargeShiftForBlock(b, -b.charge_shift);
            b.charge_shift = 0;
          }
        }
        plotter.resetZoom();
        renderAll();
        runQuant();
        $('#calStatus').textContent = 'Reverted charge calibration shift to raw spectrometer BE.';
        toast('Reset charge calibration');
      } catch (err) { toast(err.message, true); }
    });

    $('#btnSmooth').addEventListener('click', async () => {
      const blk = activeBlock();
      if (!blk) return;
      const out = await api('/api/process', { x_be: blk.x_be, y: blk.y, op: 'savgol', params: { points: +$('#sgPts').value, order: +$('#sgOrd').value } });
      blk.y = out.y;
      renderAll();
      toast('Applied Savitzky-Golay smoothing');
    });

    $('#btnDiff').addEventListener('click', async () => {
      const blk = activeBlock();
      if (!blk) return;
      const out = await api('/api/process', { x_be: blk.x_be, y: blk.y, op: 'differentiate' });
      blk.y = out.y;
      renderAll();
      toast('Computed dI/dE derivative');
    });

    $('#btnRevertRaw').addEventListener('click', () => {
      const blk = activeBlock();
      if (!blk || !blk.raw_y) return;
      blk.y = blk.raw_y.slice();
      blk.x_be = blk.raw_x_be.slice();
      blk.x_ke = blk.x_be.map((v) => blk.hv - v);
      renderAll();
      toast('Reverted to raw spectrum');
    });

    $('#btnPca').addEventListener('click', async () => {
      const idxs = [...state.checked].sort((a, b) => a - b);
      if (idxs.length < 2) return toast('Check at least 2 spectra in the right pane', true);
      const len = state.blocks[idxs[0]].y.length;
      if (idxs.some((i) => state.blocks[i].y.length !== len)) return toast('Checked spectra must have equal point counts', true);
      const mat = idxs.map((i) => state.blocks[i].y);
      try {
        const res = await api('/api/pca', { matrix: mat, n_factors: +$('#pcaFactors').value });
        idxs.forEach((bIdx, k) => { state.blocks[bIdx].y = res.reconstructed[k]; });
        $('#pcaStatus').textContent = `Reconstructed with ${res.factors_used} SVD factor(s) — ${(res.variance_explained * 100).toFixed(2)}% variance retained.`;
        renderAll();
      } catch (err) { toast(err.message, true); }
    });

    // Database
    ['input', 'change'].forEach((ev) => {
      $('#dbQuery').addEventListener(ev, () => refreshDatabase());
      $('#dbCategory').addEventListener(ev, () => refreshDatabase());
      $('#dbBe').addEventListener(ev, () => refreshDatabase());
      $('#dbTol').addEventListener(ev, () => refreshDatabase());
    });
    $('#btnDbClearBe').addEventListener('click', () => { $('#dbBe').value = ''; refreshDatabase(); });
    $('#dbTableWrap').addEventListener('click', async (e) => {
      if (e.target.dataset.dbmark !== undefined) {
        const d = state.dbItems[+e.target.dataset.dbmark];
        const idx = state.markers.findIndex((m) => m.label === `${d.formula} ${d.orbital}`);
        if (idx >= 0) state.markers.splice(idx, 1);
        else state.markers.push({ label: `${d.formula} ${d.orbital}`, be: d.be });
        renderPlot();
      } else if (e.target.dataset.dbadd !== undefined) {
        const d = state.dbItems[+e.target.dataset.dbadd];
        if (!activeBlock()) return toast('Load a spectrum first', true);
        if (d.spin_orbit_delta && d.branching_ratio) {
          await addDoublet({
            name1: `${d.formula} (${d.oxidation_state})`,
            name2: `${d.formula} j-`,
            pos: d.be,
            fwhm: d.fwhm || 1.2,
            delta: d.spin_orbit_delta,
            ratio: d.branching_ratio
          });
        } else {
          await addPeak({ name: `${d.formula} (${d.oxidation_state})`, pos: d.be, fwhm: d.fwhm || 1.2 });
        }
        showTab('components');
      }
    });

    // Exports & Project Save
    $('#btnSaveProj').addEventListener('click', () => {
      downloadText('project.xpsplot.json', JSON.stringify({ blocks: state.blocks }, null, 2), 'application/json');
    });
    $('#btnExportVms').addEventListener('click', async () => {
      if (!state.blocks.length) return toast('No blocks to export', true);
      try {
        const blob = await api('/api/export/vms', { blocks: state.blocks });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'xpsplot-export.vms';
        a.click();
      } catch (err) { toast(err.message, true); }
    });

    // DataSpace_BatchDump style Batch Convert -> .vms
    let batchQueue = [];
    const BATCH_EXTS = /\.(avg|vgd|vgp|vms|spe|txt|xy|csv|tsv|dat|asc|kal|pxt)$/i;
    const setBatchFiles = (fileList) => {
      batchQueue = Array.from(fileList || []).filter((f) => BATCH_EXTS.test(f.name));
      batchQueue.sort((a, b) => (a.webkitRelativePath || a.name).localeCompare(b.webkitRelativePath || b.name));
      $('#batchCount').textContent = `${batchQueue.length} supported file(s) selected`;
      $('#batchStatus').textContent = batchQueue.length
        ? batchQueue.slice(0, 4).map((f) => f.webkitRelativePath || f.name).join(', ') + (batchQueue.length > 4 ? ` … (+${batchQueue.length - 4})` : '')
        : 'No supported .avg / .vgd / .spe / .xy files matched.';
    };
    const dlg = $('#batchDialog');
    $('#btnBatchVms').addEventListener('click', () => {
      $('#batchStatus').textContent = '';
      if (dlg.showModal) dlg.showModal();
    });
    $('#btnBatchClose').addEventListener('click', () => dlg.close());
    $('#btnBatchCancel').addEventListener('click', () => dlg.close());
    $('#btnBatchPickFiles').addEventListener('click', () => $('#batchFilesInput').click());
    $('#btnBatchPickDir').addEventListener('click', () => $('#batchDirInput').click());
    $('#batchFilesInput').addEventListener('change', (e) => { setBatchFiles(e.target.files); e.target.value = ''; });
    $('#batchDirInput').addEventListener('change', (e) => { setBatchFiles(e.target.files); e.target.value = ''; });
    $('#btnBatchRun').addEventListener('click', async () => {
      if (!batchQueue.length) return toast('Choose files or a folder first', true);
      const modeEl = document.querySelector('input[name="batchMode"]:checked');
      const combine = !modeEl || modeEl.value === 'combine';
      $('#batchStatus').textContent = `Converting ${batchQueue.length} file(s)…`;
      try {
        const filesPayload = await Promise.all(
          batchQueue.map(async (f) => ({ filename: f.webkitRelativePath || f.name, data_b64: await fileToBase64(f) }))
        );
        const res = await api('/api/batch/vms', { files: filesPayload, combine });
        downloadBytesBase64(res.filename, res.data_b64, res.mime);
        if ($('#chkBatchLoad').checked && res.blocks && res.blocks.length) {
          await loadImported({ format: 'batch-vms', blocks: res.blocks });
        }
        const errTxt = res.errors && res.errors.length ? ` (${res.errors.length} skipped)` : '';
        $('#batchStatus').textContent = `Done: ${res.files_converted} file(s), ${res.block_count} spectrum block(s) → ${res.filename}${errTxt}`;
        toast(`Converted ${res.files_converted} file(s) → ${res.filename}`);
      } catch (err) {
        $('#batchStatus').textContent = `Error: ${err.message}`;
        toast(err.message, true);
      }
    });
    const csvCell = (v) => {
      if (v === null || v === undefined) return '';
      const s = String(v);
      return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };

    $('#btnExportCsv').addEventListener('click', async () => {
      const blk = activeBlock();
      if (!blk) return toast('No spectrum loaded', true);
      try {
        if (blk.regions && blk.regions.length) {
          const rCur = blk.regions[state.activeRegionIdx];
          if (!rCur || !rCur.bg || !rCur.indices) await recomputeRegionBg(blk, state.activeRegionIdx);
        } else if (blk.components && blk.components.length) {
          await addDefaultRegion();
        }
        const reg = blk.regions && blk.regions[state.activeRegionIdx];
        const hasComps = !!(blk.components && blk.components.length);
        let fullBg = null;
        if (reg && reg.bg && reg.indices && reg.indices.length) {
          const regMap = new Map();
          reg.indices.forEach((ptIdx, k) => regMap.set(ptIdx, k));
          let minK = 0, maxK = 0;
          reg.x.forEach((xv, k) => {
            if (xv < reg.x[minK]) minK = k;
            if (xv > reg.x[maxK]) maxK = k;
          });
          const loBg = reg.bg[minK], hiBg = reg.bg[maxK];
          const midX = 0.5 * (reg.x[minK] + reg.x[maxK]);
          fullBg = blk.x_be.map((xv, i) => {
            const rk = regMap.get(i);
            return rk !== undefined ? reg.bg[rk] : (xv >= midX ? hiBg : loBg);
          });
        } else if (hasComps) {
          fullBg = blk.y.map(() => Math.min(...blk.y));
        }

        let fullFit = null;
        if (hasComps) {
          const allIdx = blk.x_be.map((_, i) => i);
          fullFit = await api('/api/fit', {
            x_be: blk.x_be,
            y: blk.y,
            bg: fullBg,
            region_indices: allIdx,
            components: blk.components,
            evaluate_only: true
          });
        }

        const comps = (fullFit && fullFit.components) || [];
        const headers = ['BindingEnergy_eV', 'KineticEnergy_eV', 'Intensity'];
        if (fullBg) headers.push(csvCell(`Background (${reg ? reg.bg_type : 'Shirley'})`));
        if (fullFit) headers.push('FitEnvelope', 'Residual');
        comps.forEach((c) => headers.push(csvCell(`${c.name || 'Comp'} (${c.pos.toFixed(2)} eV)`)));

        const rows = [headers.join(',')];
        blk.x_be.forEach((be, i) => {
          const cols = [be, blk.x_ke[i], blk.y[i]];
          if (fullBg) cols.push(fullBg[i]);
          if (fullFit) {
            cols.push(fullFit.envelope[i]);
            cols.push(fullFit.residual[i]);
          }
          comps.forEach((c) => cols.push(c.y[i]));
          rows.push(cols.join(','));
        });
        downloadText(`${blk.name.replace(/[^A-Za-z0-9_-]+/g, '_')}.csv`, rows.join('\n'), 'text/csv');
      } catch (err) { toast(err.message, true); }
    });

    $('#btnExportParams').addEventListener('click', () => {
      if (!state.blocks.length) return toast('No spectrum loaded', true);
      const headers = [
        'Block', 'Sample', 'Source_hv_eV', 'PassEnergy', 'ChargeShift_eV',
        'Region', 'BackgroundType', 'RegionStart_BE', 'RegionEnd_BE', 'RegionArea',
        'Fit_R2', 'Fit_ReducedChi2', 'Fit_ResidualSTD',
        'CompIndex', 'Component', 'Lineshape',
        'Position_BE_eV', 'Position_Err', 'Pos_Fix', 'Pos_Min', 'Pos_Max', 'Pos_Link', 'Pos_Offset_eV',
        'FWHM_eV', 'FWHM_Err', 'FWHM_Fix', 'FWHM_Min', 'FWHM_Max', 'FWHM_Link', 'FWHM_Ratio',
        'Area', 'Area_Err', 'Area_Pct_Env', 'Area_Fix', 'Area_Min', 'Area_Max', 'Area_Link', 'Area_Ratio',
        'RSF'
      ];
      const rows = [headers.join(',')];
      const linkName = (comps, refId) => {
        if (!refId) return 'none';
        const ref = comps.find((x) => x.id === refId);
        return ref ? ref.name : refId;
      };
      const blocksToExport = state.blocks.filter((b) => (b.components && b.components.length) || (b.regions && b.regions.length));
      const srcBlocks = blocksToExport.length ? blocksToExport : [activeBlock()].filter(Boolean);

      srcBlocks.forEach((b) => {
        const reg = (b.regions && b.regions[0]) || {};
        const fr = b.fitResult || {};
        const comps = b.components || [];
        const totArea = comps.reduce((s, x) => s + (Number(x.area) || 0), 0) || 1;
        const baseMeta = [
          b.name, (b.metadata && b.metadata.sample) || 'N/A', b.hv ?? 1486.6, b.pass_energy ?? 0, (b.charge_shift || 0).toFixed(3),
          reg.name || 'none', reg.bg_type || 'none', reg.e_start ?? Math.max(...b.x_be), reg.e_end ?? Math.min(...b.x_be), reg.area !== undefined ? reg.area.toFixed(2) : 0,
          fr.r2 !== undefined ? fr.r2.toFixed(5) : 0, fr.reduced_chi2 !== undefined ? fr.reduced_chi2.toFixed(3) : 0, fr.residual_std !== undefined ? fr.residual_std.toFixed(3) : 0
        ];
        if (!comps.length) {
          rows.push([...baseMeta, 0, 'none', 'none', 0, 0, false, 'auto', 'auto', 'none', 0, 0, 0, false, 'auto', 'auto', 'none', 1, 0, 0, 0, false, 'auto', 'auto', 'none', 1, reg.rsf ?? 1.0].map(csvCell).join(','));
          return;
        }
        comps.forEach((c, idx) => {
          const cons = c.constraints || {};
          const errs = c.errors || {};
          const pct = c.pct_area != null ? c.pct_area : (100 * (Number(c.area) || 0) / totArea);
          const vals = [
            ...baseMeta,
            idx + 1, c.name, c.lineshape,
            c.pos, errs.pos ?? 0, !!c.fix_pos, c.pos_min ?? 'auto', c.pos_max ?? 'auto', linkName(comps, cons.pos_ref && cons.pos_ref.ref_id), (cons.pos_ref && cons.pos_ref.ref_id) ? (cons.pos_ref.offset ?? 0) : 0,
            c.fwhm, errs.fwhm ?? 0, !!c.fix_fwhm, c.fwhm_min ?? 'auto', c.fwhm_max ?? 'auto', linkName(comps, cons.fwhm_ref && cons.fwhm_ref.ref_id), (cons.fwhm_ref && cons.fwhm_ref.ref_id) ? (cons.fwhm_ref.ratio ?? 1) : 1,
            c.area, errs.area ?? 0, pct.toFixed(2), !!c.fix_area, c.area_min ?? 'auto', c.area_max ?? 'auto', linkName(comps, cons.area_ref && cons.area_ref.ref_id), (cons.area_ref && cons.area_ref.ref_id) ? (cons.area_ref.ratio ?? 1) : 1,
            c.rsf ?? 1.0
          ];
          rows.push(vals.map(csvCell).join(','));
        });
      });
      const blk = activeBlock();
      const stem = (blk ? blk.name : 'xpsplot').replace(/[^A-Za-z0-9_-]+/g, '_');
      downloadText(`${stem}_parameters.csv`, rows.join('\n'), 'text/csv');
      toast(`Exported ${rows.length - 1} parameter row(s)`);
    });
    $('#btnExportSvg').addEventListener('click', async () => {
      const blk = activeBlock();
      if (blk && blk.components && blk.components.length && !blk.fitResult) {
        await ensureComponentCurves(blk).catch(() => {});
        renderPlot();
      }
      const svg = plotter.exportSVG();
      if (svg) downloadText('xpsplot-spectrum.svg', svg, 'image/svg+xml');
    });
    $('#btnFigure').addEventListener('click', () => {
      if (!window.XPSFigure) return toast('Figure module failed to load', true);
      Promise.all(state.blocks.map((b) => (b.components && b.components.length && !b.fitResult ? ensureComponentCurves(b).catch(() => null) : null)))
        .then(() => window.XPSFigure.open({ state, toast }));
    });
    $('#btnExportPng').addEventListener('click', async () => {
      const blk = activeBlock();
      if (blk && blk.components && blk.components.length && !blk.fitResult) {
        await ensureComponentCurves(blk).catch(() => {});
        renderPlot();
      }
      const url = plotter.exportPNG();
      const a = document.createElement('a');
      a.href = url;
      a.download = 'xpsplot-spectrum.png';
      a.click();
    });
  }

  async function init() {
    applyTheme(state.theme);
    bind();
    try {
      let h = null;
      if (!location.hostname.endsWith('.github.io')) {
        try {
          const probe = await fetch('/api/health');
          const ct = probe.headers.get('Content-Type') || '';
          if (probe.ok && ct.includes('application/json')) h = await probe.json();
        } catch (_) {}
      }
      if (h && h.local_paths === false && $('#btnOpenPath')) $('#btnOpenPath').hidden = true;   // server refuses path imports (public host)
      if (!h && window.XPSPyodideBridge) {
        usePyodide = true;
        if ($('#btnOpenPath')) $('#btnOpenPath').hidden = true;
        $('#plotTitle').textContent = 'Starting browser Python engine (Pyodide: NumPy + SciPy)…';
        toast('First load fetches NumPy & SciPy in-browser (~10s)…');
        await window.XPSPyodideBridge.boot((msg) => { $('#plotTitle').textContent = msg; });
        h = await api('/api/health');
      }
      await refreshDatabase();
      if (h && h.initial_file) {
        await loadImported(await api('/api/import', { path: h.initial_file }));
      } else {
        await loadImported(await api('/api/demo?name=tio2_defect'));
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  init();
})();
