/* XPS Plot — publication-quality figure builder.
   Builds a vector SVG in physical units (1 user unit = 1 pt, sized in inches) from the loaded spectra and fits:
   journal column widths, grid of lettered panels or stacked offset spectra, raw data as dots/line, background,
   filled components, envelope, residual strip, peak labels / legend, inward ticks with minor + mirrored ticks.
   Exports SVG, PNG (with the DPI written into the file) and PDF (vector, through the print dialog). */
(function () {
  'use strict';

  const PT = 72;

  /* width in inches */
  const JOURNALS = [
    ['acs1', 'ACS — single column (3.25 in / 82.6 mm)', 3.25],
    ['acs2', 'ACS — double column (7.0 in / 177.8 mm)', 7.0],
    ['rsc1', 'RSC — single column (8.3 cm)', 8.3 / 2.54],
    ['rsc2', 'RSC — double column (17.1 cm)', 17.1 / 2.54],
    ['els1', 'Elsevier — single column (9 cm)', 9 / 2.54],
    ['els2', 'Elsevier — double column (19 cm)', 19 / 2.54],
    ['nat1', 'Nature — single column (89 mm)', 89 / 25.4],
    ['nat2', 'Nature — double column (183 mm)', 183 / 25.4],
    ['wiley1', 'Wiley — single column (8.5 cm)', 8.5 / 2.54],
    ['wiley2', 'Wiley — double column (17.5 cm)', 17.5 / 2.54],
    ['aps1', 'APS / AIP — single column (3.4 in)', 3.4],
    ['aps2', 'APS / AIP — double column (7.0 in)', 7.0],
    ['custom', 'Custom width', null]
  ];

  const FONTS = {
    Arial: 'Arial, Helvetica, "Liberation Sans", "Nimbus Sans", sans-serif',
    Helvetica: 'Helvetica, Arial, "Liberation Sans", "Nimbus Sans", sans-serif',
    'Times New Roman': '"Times New Roman", Times, "Liberation Serif", "Nimbus Roman", serif',
    'DejaVu Sans': '"DejaVu Sans", Verdana, sans-serif'
  };

  /* comps: component colours; env: envelope; data: experimental points */
  const PALETTES = {
    okabe: { label: 'Colour-blind safe (Okabe–Ito)', comps: ['#0072B2', '#009E73', '#E69F00', '#CC79A7', '#56B4E9', '#999999', '#F0E442', '#882255'], env: '#D55E00', bg: '#555555' },
    classic: { label: 'Classic (blue / green / orange / purple)', comps: ['#1f77b4', '#2ca02c', '#ff7f0e', '#9467bd', '#17becf', '#8c564b', '#e377c2', '#bcbd22'], env: '#d62728', bg: '#555555' },
    gray: { label: 'Greyscale (black & white print)', comps: ['#222222', '#555555', '#888888', '#aaaaaa', '#333333', '#666666', '#999999', '#bbbbbb'], env: '#000000', bg: '#666666' }
  };

  const DEFAULTS = {
    preset: 'acs1', widthIn: 3.25, heightMode: 'auto', aspect: 0.78, heightIn: 3.0, dpi: 600, transparent: false,
    layout: 'grid', cols: 1, offset: 0.55, panelLetters: false, letterStyle: '(a)', coreLabel: 'tr',
    dataStyle: 'dots', dotSize: 1.5, dataColor: '#000000', lwData: 0.6,
    showBg: true, showEnv: true, showComps: true, fillComps: true, fillAlpha: 0.30, showResidual: true, resPos: 'top', resFrac: 0.2,
    peakLabels: 'name', legend: 'none', legendInfo: 'be', legData: true, legEnv: true, legBg: true, legComps: true, legendFrame: false, fsLegend: 6.5, labels: {}, palette: 'okabe', lwFit: 1.0, lwComp: 0.6,
    xRange: 'data', regionPad: 1.5, xMin: '', xMax: '', minorTicks: true, mirrorTicks: true, ticksIn: true, yTicks: 'none', normalize: 'none',
    xLabel: '', yLabel: '', lwAxis: 0.6,
    font: 'Arial', fsAxis: 8, fsTick: 7, fsLabel: 6.5, fsPanel: 9, prettyNames: true
  };

  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const f2 = (v) => (Math.round(v * 100) / 100).toString();
  const num = (v, d) => { const n = parseFloat(v); return Number.isFinite(n) ? n : d; };

  /* ---------- text with sub/superscripts ----------
     Explicit markup: ^{4+} or ^2 → superscript, _{3/2} or _2 → subscript (Ti^{4+} 2p_{3/2}, cm^{-1}).
     With "auto" on, plain text is also formatted the chemistry way: 2p3/2 → 2p₃/₂, Ti4+ → Ti⁴⁺, TiO2 → TiO₂.
     Rendered as dy-shifted tspans that always return to the baseline, so every SVG viewer and editor shows it. */
  function autoSegs(s) {
    const re = /(\d[spdf])(\d\/2)|([A-Z][a-z]?)(\d?[+−-])(?![\w])|([A-Za-z)])(\d+)(?![\d/spdf+−-])/g;
    const segs = []; let last = 0, m;
    const push = (t, k) => { if (t) segs.push({ t, k }); };
    while ((m = re.exec(s))) {
      push(s.slice(last, m.index), 0);
      if (m[1]) { push(m[1], 0); push(m[2], -1); } else if (m[3]) { push(m[3], 0); push(m[4], 1); } else { push(m[5], 0); push(m[6], -1); }
      last = re.lastIndex;
    }
    push(s.slice(last), 0);
    return segs;
  }
  function segments(s, auto) {
    s = String(s ?? '');
    const re = /([\^_])(?:\{([^{}]*)\}|([A-Za-z0-9+−*-]))/g;
    const segs = []; let last = 0, m;
    const plain = (t) => { if (t) (auto ? autoSegs(t) : [{ t, k: 0 }]).forEach((x) => segs.push(x)); };
    while ((m = re.exec(s))) {
      plain(s.slice(last, m.index));
      const t = m[2] ?? m[3];
      if (t) segs.push({ t: t.replace(/-/g, '−'), k: m[1] === '^' ? 1 : -1 });
      last = re.lastIndex;
    }
    plain(s.slice(last));
    return segs;
  }
  function rich(s, fs, auto) {
    let shift = 0, out = '';
    segments(s, auto).forEach(({ t, k }) => {
      const sh = k > 0 ? -fs * 0.38 : k < 0 ? fs * 0.22 : 0, dy = sh - shift;
      shift = sh;
      out += `<tspan${k ? ` font-size="${f2(fs * 0.7)}"` : ''}${dy ? ` dy="${f2(dy)}"` : ''}>${esc(t).replace(/ /g, ' ')}</tspan>`;
    });
    if (shift) out += `<tspan dy="${f2(-shift)}">​</tspan>`;
    return out;
  }
  /** Approximate printed width in pt (sans-serif average glyph ≈ 0.53 em). */
  function textW(s, fs, auto) {
    return segments(s, auto).reduce((w, { t, k }) => w + t.length * (k ? 0.7 : 1), 0) * fs * 0.53;
  }

  /* ---------- ticks ---------- */
  function makeTicks(lo, hi, target) {
    const range = hi - lo;
    if (!(range > 0)) return { ticks: [lo], step: 1, dec: 0 };
    const raw = range / Math.max(2, target), p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p;
    const step = (m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10) * p;
    const ticks = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) ticks.push(+v.toFixed(10));
    const dec = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
    return { ticks, step, dec: Math.min(dec, 6), mant: Math.round(step / p) };
  }
  const fmtTick = (v, dec) => { const s = v.toFixed(dec); return /^-0(\.0+)?$/.test(s) ? s.slice(1) : s; };

  /* ---------- per-block data ---------- */
  function prepPanel(blk, S, ctx) {
    const hv = blk.hv || 1486.6;
    const X = (be) => (ctx.useKE ? hv - be : be);
    const xs = Array.from(ctx.useKE ? (blk.x_ke || blk.x_be.map((v) => hv - v)) : blk.x_be);
    const regs = blk.regions || [];
    const reg = regs.length ? regs[Math.min(ctx.regionIdx || 0, regs.length - 1)] : null;
    const fr = blk.fitResult && blk.fitResult.components && blk.fitResult.x ? blk.fitResult : null;
    const P = { blk, xs, ys: Array.from(blk.y), fit: null, bg: null, region: null };
    P.title = [blk.element, blk.transition].filter(Boolean).join(' ').trim() || blk.name || '';
    P.key = blk.name || P.title;
    if (reg && reg.x && reg.bg && reg.x.length === reg.bg.length) P.bg = { x: reg.x.map(X), y: reg.bg };
    if (reg && Number.isFinite(reg.e_start) && Number.isFinite(reg.e_end)) P.region = [X(reg.e_start), X(reg.e_end)];
    if (fr) {
      P.fit = {
        x: fr.x.map(X), env: fr.envelope || null, res: fr.residual || null,
        comps: fr.components.map((c) => ({ name: c.name, pos: X(c.pos), fwhm: c.fwhm, pct: c.pct_area, y: c.y }))
      };
      if (!P.bg && reg && reg.bg && reg.bg.length === fr.x.length) P.bg = { x: P.fit.x, y: reg.bg };
    }
    return P;
  }
  function minMax(arr, from, to) {
    let lo = Infinity, hi = -Infinity;
    for (let i = from || 0; i < (to ?? arr.length); i++) { const v = arr[i]; if (v < lo) lo = v; if (v > hi) hi = v; }
    return [lo, hi];
  }
  function xRangeOf(P, S) {
    let [lo, hi] = minMax(P.xs);
    if (S.xRange === 'region' && P.region) {
      const a = Math.min(...P.region) - S.regionPad, b = Math.max(...P.region) + S.regionPad;
      lo = Math.max(lo, a); hi = Math.min(hi, b);
    }
    if (S.xRange === 'manual') {
      const a = num(S.xMin, NaN), b = num(S.xMax, NaN);
      const lo2 = Number.isFinite(a) && Number.isFinite(b) ? Math.min(a, b) : a, hi2 = Number.isFinite(a) && Number.isFinite(b) ? Math.max(a, b) : b;
      if (Number.isFinite(lo2)) lo = lo2;
      if (Number.isFinite(hi2)) hi = hi2;
    }
    if (!(hi > lo)) { hi = lo + 1; }
    return [lo, hi];
  }

  /* ---------- the figure ---------- */
  function build(spec, blocks, ctx) {
    const S = Object.assign({}, DEFAULTS, spec || {});
    ctx = Object.assign({ useKE: false, reverseBE: true, regionIdx: 0 }, ctx || {});
    const pal = PALETTES[S.palette] || PALETTES.okabe;
    const fam = FONTS[S.font] || FONTS.Arial;
    const W = Math.max(1, num(S.widthIn, 3.25)) * PT;
    const rev = !ctx.useKE && ctx.reverseBE;
    const panels = (blocks || []).filter(Boolean).map((b) => prepPanel(b, S, ctx));
    const overlay = S.layout === 'overlay' && panels.length > 1;
    const fsA = num(S.fsAxis, 8), fsT = num(S.fsTick, 7), fsL = num(S.fsLabel, 6.5), fsP = num(S.fsPanel, 9);
    const lwAx = num(S.lwAxis, 0.6);
    const letters = (i) => {
      const c = String.fromCharCode(97 + (i % 26)), st = S.letterStyle;
      return st === 'a' ? c : st === 'A' ? c.toUpperCase() : st === '(A)' ? `(${c.toUpperCase()})` : st === 'a)' ? `${c})` : `(${c})`;
    };
    if (!panels.length) {
      const h = 120;
      return { svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${f2(W / PT)}in" height="${f2(h / PT)}in" viewBox="0 0 ${f2(W)} ${h}"><rect width="100%" height="100%" fill="#fff"/><text x="${f2(W / 2)}" y="60" text-anchor="middle" font-family="${fam}" font-size="9" fill="#555">Select at least one spectrum</text></svg>`, widthIn: W / PT, heightIn: h / PT };
    }

    /* user labels (with ^{sup} / _{sub} markup); blank → default */
    const L = (key, def) => { const v = S.labels && S.labels[key]; return v != null && String(v).trim() !== '' ? String(v) : def; };
    const compLabel = (P, c) => L(`c:${P.key}:${c.name}`, c.name);
    const specLabel = (P) => L(`s:${P.key}`, P.key);
    const auto = !!S.prettyNames, fsG = num(S.fsLegend, 6.5);
    const dataKind = S.dataStyle === 'line' ? 'line' : S.dataStyle === 'open' ? 'open' : 'dot';
    const legendFor = (plist) => {
      if (S.legend === 'none') return [];
      if (overlay) return plist.map((Q, qi) => ({ label: specLabel(Q), kind: dataKind, color: pal.comps[qi % pal.comps.length] }));
      const P = plist[0], items = [];
      if (S.legData) items.push({ label: L('d', 'Experimental'), kind: dataKind, color: S.dataColor || '#000000' });
      if (P.fit) {
        if (S.legEnv && S.showEnv && P.fit.env) items.push({ label: L('e', 'Fit envelope'), kind: 'line', color: pal.env, lw: num(S.lwFit, 1) });
        if (S.legBg && S.showBg && P.bg) items.push({ label: L('b', 'Background'), kind: 'dash', color: pal.bg });
        if (S.legComps && S.showComps) P.fit.comps.forEach((c, ci) => {
          const info = S.legendInfo === 'name' ? '' : S.legendInfo === 'be' ? ` (${c.pos.toFixed(2)} eV)`
            : ` (${c.pos.toFixed(2)} eV${Number.isFinite(c.pct) ? `, ${c.pct.toFixed(1)}%` : ''})`;
          items.push({ label: compLabel(P, c) + info, kind: S.fillComps ? 'fill' : 'line', color: pal.comps[ci % pal.comps.length] });
        });
      }
      return items;
    };
    const legendSets = overlay ? [legendFor(panels)] : panels.map((P) => legendFor([P]));
    const legSw = 11, legGap = 3, legPad = 2.5;
    const legendW = (items) => (items.length ? legSw + legGap + Math.max(...items.map((it) => textW(it.label, fsG, auto))) : 0);
    const outLegW = S.legend === 'out' ? Math.max(0, ...legendSets.map(legendW)) : 0;

    const hasRes = !overlay && S.showResidual && panels.some((P) => P.fit && P.fit.res);
    const yTickMode = S.yTicks === 'auto' && S.normalize === 'none' ? 'auto' : S.yTicks === 'auto' ? 'auto' : 'none';
    const cols = overlay ? 1 : Math.max(1, Math.min(4, Math.round(num(S.cols, 1)), panels.length));
    const nCells = overlay ? 1 : panels.length, rows = Math.ceil(nCells / cols);
    const cellW = W / cols;
    const showTop = !overlay && (S.panelLetters || S.coreLabel !== 'none');
    const mL = (yTickMode === 'auto' ? fsT * 3.4 : fsT * 0.6) + fsA * 1.5;
    const mR = 7 + (outLegW ? outLegW + 8 + (S.legendFrame ? legPad * 2 : 0) : 0), mT = (S.panelLetters ? fsP * 1.35 : 0) + 5, mB = fsT * 1.35 + fsA * 1.55 + 3;
    const plotW = cellW - mL - mR;
    const resH0 = hasRes ? 0 : 0;
    let plotH = plotW * num(S.aspect, 0.78), resH = 0, resGap = 3;
    if (hasRes) resH = Math.max(18, plotH * num(S.resFrac, 0.2));
    let cellH = mT + resH + (hasRes ? resGap : 0) + plotH + mB;
    if (S.heightMode === 'fixed') {
      const H = num(S.heightIn, 3) * PT, ch = H / rows;
      const avail = ch - mT - mB - (hasRes ? resGap : 0);
      resH = hasRes ? Math.max(18, avail * num(S.resFrac, 0.2) / (1 + num(S.resFrac, 0.2))) : 0;
      plotH = Math.max(40, avail - resH);
      cellH = ch;
    }
    void resH0;
    const H = cellH * rows;

    const out = [];
    const defs = [];
    out.push(`<g font-family='${fam.replace(/'/g, '')}' fill="#000">`);
    const dataCol = S.dataColor || '#000000';

    const drawPanel = (cx, cy, idx, plist, legendItems) => {
      const P = plist[0];
      const px = cx + mL, topY = cy + mT;
      const resY = S.resPos === 'bottom' ? topY + plotH + resGap : topY;
      const py = S.resPos === 'bottom' || !hasRes ? topY : topY + resH + resGap;
      const bottomEdge = hasRes && S.resPos === 'bottom' ? resY + resH : py + plotH;

      /* x range */
      let lo = Infinity, hi = -Infinity;
      plist.forEach((Q) => { const r = xRangeOf(Q, S); lo = Math.min(lo, r[0]); hi = Math.max(hi, r[1]); });
      const sx = (v) => (rev ? px + (hi - v) / (hi - lo) * plotW : px + (v - lo) / (hi - lo) * plotW);

      /* y transform (normalisation) per panel / per curve */
      const trans = plist.map((Q, qi) => {
        let i0 = 0; while (i0 < Q.xs.length && (Q.xs[i0] < lo || Q.xs[i0] > hi)) i0++;
        let yLo = Infinity, yHi = -Infinity;
        for (let i = 0; i < Q.xs.length; i++) if (Q.xs[i] >= lo && Q.xs[i] <= hi) { if (Q.ys[i] < yLo) yLo = Q.ys[i]; if (Q.ys[i] > yHi) yHi = Q.ys[i]; }
        if (!Number.isFinite(yLo)) { yLo = 0; yHi = 1; }
        if (Q.bg) for (let i = 0; i < Q.bg.x.length; i++) if (Q.bg.x[i] >= lo && Q.bg.x[i] <= hi && Q.bg.y[i] < yLo) yLo = Q.bg.y[i];
        let scale = 1, off = 0;
        if (overlay || S.normalize === 'minmax') { scale = 1 / Math.max(yHi - yLo, 1e-12); off = yLo; }
        else if (S.normalize === 'max') scale = 1 / Math.max(yHi, 1e-12);
        const shift = overlay ? qi * num(S.offset, 0.55) : 0;
        void i0;
        return { scale, off, shift, f: (y) => (y - off) * scale + shift, yLo, yHi };
      });
      let dLo = Infinity, dHi = -Infinity;
      trans.forEach((T) => { dLo = Math.min(dLo, T.f(T.yLo)); dHi = Math.max(dHi, T.f(T.yHi)); });
      const span = Math.max(dHi - dLo, 1e-12);
      const labelsAbove = !overlay && P.fit && S.showComps && S.peakLabels !== 'none';
      /* headroom above the tallest data, in pt: peak labels + the panel title row (so they never collide) */
      const needPt = 5 + (labelsAbove ? (S.peakLabels === 'both' ? 2 : 1) * fsL * 1.15 + 3 : 0)
        + (!overlay && S.coreLabel !== 'none' && P.title ? fsA * 1.25 + 3 : 0) + (overlay ? plotH * 0.12 : 0);
      const yLo = dLo - span * 0.035, fTop = Math.min(0.6, Math.max(0.06, needPt / plotH));
      const yHi = (dHi - fTop * yLo) / (1 - fTop);
      const sy = (v) => py + plotH - (v - yLo) / (yHi - yLo) * plotH;

      const id = `clip${idx}`;
      defs.push(`<clipPath id="${id}"><rect x="${f2(px)}" y="${f2(py)}" width="${f2(plotW)}" height="${f2(plotH)}"/></clipPath>`);
      if (hasRes) defs.push(`<clipPath id="${id}r"><rect x="${f2(px)}" y="${f2(resY)}" width="${f2(plotW)}" height="${f2(resH)}"/></clipPath>`);

      /* curves */
      const poly = (xa, ya, f, stroke, lw, dash) => {
        const pts = [];
        for (let i = 0; i < xa.length; i++) pts.push(`${f2(sx(xa[i]))},${f2(sy(f(ya[i])))}`);
        return `<polyline fill="none" stroke="${stroke}" stroke-width="${lw}" stroke-linejoin="round" stroke-linecap="round"${dash ? ` stroke-dasharray="${dash}"` : ''} points="${pts.join(' ')}"/>`;
      };
      out.push(`<g clip-path="url(#${id})">`);
      const placed = [];
      plist.forEach((Q, qi) => {
        const T = trans[qi], col = overlay ? pal.comps[qi % pal.comps.length] : dataCol;
        if (!overlay && Q.fit) {
          const fx = Q.fit.x;
          if (S.showBg && Q.bg) out.push(poly(Q.bg.x, Q.bg.y, T.f, pal.bg, num(S.lwComp, 0.6), '3,2'));
          if (S.showComps) {
            Q.fit.comps.forEach((c, ci) => {
              const cc = pal.comps[ci % pal.comps.length];
              if (S.fillComps && Q.bg && Q.bg.y.length === c.y.length) {
                const top = [], bot = [];
                for (let i = 0; i < fx.length; i++) top.push(`${f2(sx(fx[i]))},${f2(sy(T.f(c.y[i])))}`);
                for (let i = fx.length - 1; i >= 0; i--) bot.push(`${f2(sx(fx[i]))},${f2(sy(T.f(Q.bg.y[i])))}`);
                out.push(`<polygon fill="${cc}" fill-opacity="${num(S.fillAlpha, 0.3)}" stroke="none" points="${top.join(' ')} ${bot.join(' ')}"/>`);
              }
              out.push(poly(fx, c.y, T.f, cc, num(S.lwComp, 0.6)));
            });
          }
          if (S.showEnv && Q.fit.env) out.push(poly(fx, Q.fit.env, T.f, pal.env, num(S.lwFit, 1)));
        }
        /* experimental data */
        const style = overlay && S.dataStyle === 'dots' ? 'dots' : S.dataStyle;
        const stride = style === 'line' ? 1 : Math.max(1, Math.ceil(Q.xs.length / (style === 'open' ? 400 : 1500)));
        if (style === 'line') out.push(poly(Q.xs, Q.ys, T.f, col, num(S.lwData, 0.6) + (Q.fit ? 0.2 : 0)));
        else if (style === 'open') {
          const r = num(S.dotSize, 1.5) / 2, parts = [];
          for (let i = 0; i < Q.xs.length; i += stride) parts.push(`<circle cx="${f2(sx(Q.xs[i]))}" cy="${f2(sy(T.f(Q.ys[i])))}" r="${f2(r)}"/>`);
          out.push(`<g fill="none" stroke="${col}" stroke-width="0.4">${parts.join('')}</g>`);
        } else {
          const d = [];
          for (let i = 0; i < Q.xs.length; i += stride) d.push(`M${f2(sx(Q.xs[i]))} ${f2(sy(T.f(Q.ys[i])))}h0`);
          out.push(`<path d="${d.join('')}" fill="none" stroke="${col}" stroke-width="${num(S.dotSize, 1.5)}" stroke-linecap="round"/>`);
        }
        if (overlay && !legendItems.length) { // no legend: label each stacked spectrum just above its right-hand baseline
          const ty = sy(T.f(T.yLo) + 0.1);
          out.push(`<text x="${f2(px + plotW - 3)}" y="${f2(ty - 1)}" font-size="${fsL}" text-anchor="end" fill="${col}">${rich(specLabel(Q), fsL, auto)}</text>`);
        }
      });
      out.push('</g>');

      /* peak labels (non-overlay, fitted panel) */
      if (!overlay && P.fit && S.showComps) {
        const T = trans[0];
        P.fit.comps.forEach((c, ci) => {
          const cc = pal.comps[ci % pal.comps.length];
          if (S.peakLabels === 'none') return;
          if (c.pos < Math.min(lo, hi) || c.pos > Math.max(lo, hi)) return;
          let top = -Infinity; for (let i = 0; i < c.y.length; i++) if (c.y[i] > top) top = c.y[i];
          const name = compLabel(P, c), be = c.pos.toFixed(1);
          const lines = S.peakLabels === 'be' ? [be] : S.peakLabels === 'both' ? [name, `(${be})`] : [name];
          const lh = fsL * 1.15, wTxt = Math.max(...lines.map((ln) => textW(ln, fsL, auto)));
          let x = sx(c.pos); x = Math.min(Math.max(x, px + wTxt / 2 + 1), px + plotW - wTxt / 2 - 1);
          // sit above the envelope (and data) across the label's whole width, not just above this component
          for (const [xa, ya] of [[P.fit.x, S.showEnv ? P.fit.env : null], [P.xs, P.ys]]) {
            if (ya) for (let i = 0; i < xa.length; i++) { const d = Math.abs(sx(xa[i]) - x); if (d <= wTxt / 2 + 1 && ya[i] > top) top = ya[i]; }
          }
          let yb = sy(T.f(top)) - 3 - (lines.length - 1) * lh;
          for (let k = 0; k < 8; k++) {
            const box = { x0: x - wTxt / 2, x1: x + wTxt / 2, y0: yb - lh, y1: yb + (lines.length - 1) * lh + 2 };
            if (!placed.some((p) => box.x0 < p.x1 && box.x1 > p.x0 && box.y0 < p.y1 && box.y1 > p.y0)) { placed.push(box); break; }
            yb -= lh * lines.length;
          }
          yb = Math.max(yb, py + lh);
          const txt = lines.map((ln, li) => `<tspan x="${f2(x)}" dy="${li ? f2(lh) : 0}">${li === 0 && S.peakLabels !== 'be' ? rich(ln, fsL, auto) : esc(ln)}</tspan>`).join('');
          out.push(`<text x="${f2(x)}" y="${f2(yb)}" font-size="${fsL}" text-anchor="middle" fill="${cc}" stroke="#ffffff" stroke-width="${f2(fsL * 0.22)}" stroke-linejoin="round" paint-order="stroke">${txt}</text>`);
        });
      }

      /* residual strip */
      if (hasRes && P.fit && P.fit.res) {
        const T = trans[0], r = P.fit.res.map((v) => v * T.scale);
        const rMax = Math.max(1e-9, ...r.map(Math.abs)) * 1.25;
        const ry = (v) => resY + resH / 2 - v / rMax * (resH / 2);
        out.push(`<g clip-path="url(#${id}r)"><line x1="${f2(px)}" y1="${f2(ry(0))}" x2="${f2(px + plotW)}" y2="${f2(ry(0))}" stroke="#888" stroke-width="0.4" stroke-dasharray="2,2"/>`);
        out.push(`<polyline fill="none" stroke="#444" stroke-width="0.5" stroke-linejoin="round" points="${P.fit.x.map((x, i) => `${f2(sx(x))},${f2(ry(r[i]))}`).join(' ')}"/></g>`);
        out.push(`<rect x="${f2(px)}" y="${f2(resY)}" width="${f2(plotW)}" height="${f2(resH)}" fill="none" stroke="#000" stroke-width="${lwAx}"/>`);
        out.push(`<text x="${f2(px + 3)}" y="${f2(resY + fsL + 1)}" font-size="${fsL}" fill="#444" stroke="#ffffff" stroke-width="${f2(fsL * 0.22)}" stroke-linejoin="round" paint-order="stroke">Residual</text>`);
      }

      /* frame + ticks */
      out.push(`<rect x="${f2(px)}" y="${f2(py)}" width="${f2(plotW)}" height="${f2(plotH)}" fill="none" stroke="#000" stroke-width="${lwAx}"/>`);
      const dirIn = S.ticksIn ? 1 : -1, majL = 3.2, minL = 1.8;
      const xt = makeTicks(Math.min(lo, hi), Math.max(lo, hi), Math.max(3, Math.min(10, Math.floor(plotW / (fsT * 5.2)))));
      const tickPath = [];
      const hLine = (x, y0, len) => `M${f2(x)} ${f2(y0)}v${f2(-len * dirIn)}`;
      const edges = [py + plotH];
      if (S.mirrorTicks) edges.push(py);
      const extraEdges = hasRes ? [resY + resH].concat(S.mirrorTicks ? [resY] : []) : [];
      xt.ticks.forEach((t) => {
        const x = sx(t);
        edges.forEach((e, k) => { tickPath.push(`M${f2(x)} ${f2(e)}v${f2((k === 0 ? -majL : majL) * dirIn)}`); });
        extraEdges.forEach((e, k) => { tickPath.push(`M${f2(x)} ${f2(e)}v${f2((k === 0 ? -majL : majL) * dirIn)}`); });
      });
      void hLine;
      if (S.minorTicks && xt.step) {
        const sub = xt.mant === 2 ? 4 : 5, ms = xt.step / sub;
        for (let v = Math.ceil(Math.min(lo, hi) / ms - 1e-9) * ms; v <= Math.max(lo, hi) + 1e-9; v += ms) {
          if (Math.abs(v / xt.step - Math.round(v / xt.step)) < 1e-6) continue;
          const x = sx(v);
          edges.forEach((e, k) => { tickPath.push(`M${f2(x)} ${f2(e)}v${f2((k === 0 ? -minL : minL) * dirIn)}`); });
        }
      }
      /* y ticks */
      let yScaleK = 0;
      if (yTickMode === 'auto') {
        const maxAbs = Math.max(Math.abs(yLo), Math.abs(yHi));
        if (S.normalize === 'none' && !overlay && maxAbs >= 1e4) yScaleK = 3 * Math.floor(Math.log10(maxAbs) / 3);
        const yt = makeTicks(yLo, yHi, Math.max(3, Math.min(8, Math.floor(plotH / (fsT * 3.6)))));
        const dk = Math.pow(10, yScaleK);
        yt.ticks.forEach((t) => {
          const y = sy(t); if (y < py - 0.5 || y > py + plotH + 0.5) return;
          tickPath.push(`M${f2(px)} ${f2(y)}h${f2(majL * dirIn)}`);
          if (S.mirrorTicks) tickPath.push(`M${f2(px + plotW)} ${f2(y)}h${f2(-majL * dirIn)}`);
          out.push(`<text x="${f2(px - 3)}" y="${f2(y + fsT * 0.35)}" font-size="${fsT}" text-anchor="end">${esc(fmtTick(t / dk, yScaleK ? Math.max(0, yt.dec - 0) : yt.dec))}</text>`);
        });
        if (S.minorTicks) {
          const ms = yt.step / (yt.mant === 2 ? 4 : 5);
          for (let v = Math.ceil(yLo / ms - 1e-9) * ms; v <= yHi; v += ms) {
            if (Math.abs(v / yt.step - Math.round(v / yt.step)) < 1e-6) continue;
            const y = sy(v); if (y < py || y > py + plotH) continue;
            tickPath.push(`M${f2(px)} ${f2(y)}h${f2(minL * dirIn)}`);
            if (S.mirrorTicks) tickPath.push(`M${f2(px + plotW)} ${f2(y)}h${f2(-minL * dirIn)}`);
          }
        }
      }
      out.push(`<path d="${tickPath.join('')}" fill="none" stroke="#000" stroke-width="${lwAx}"/>`);
      xt.ticks.forEach((t) => {
        out.push(`<text x="${f2(sx(t))}" y="${f2(bottomEdge + fsT * 1.05 + 2)}" font-size="${fsT}" text-anchor="middle">${esc(fmtTick(t, xt.dec))}</text>`);
      });
      /* axis titles */
      const xl = S.xLabel || (ctx.useKE ? 'Kinetic Energy (eV)' : 'Binding Energy (eV)');
      out.push(`<text x="${f2(px + plotW / 2)}" y="${f2(bottomEdge + fsT * 1.05 + 2 + fsA * 1.2 + 1)}" font-size="${fsA}" text-anchor="middle">${rich(xl, fsA, false)}</text>`);
      const yl = S.yLabel || (S.normalize !== 'none' || overlay ? 'Normalized intensity (a.u.)'
        : yTickMode !== 'auto' ? 'Intensity (a.u.)' : yScaleK ? `Intensity (×10^{${yScaleK}} counts)` : 'Intensity (counts)');
      const yx = cx + fsA * 1.05;
      out.push(`<text transform="translate(${f2(yx)} ${f2(py + plotH / 2)}) rotate(-90)" font-size="${fsA}" text-anchor="middle">${rich(yl, fsA, false)}</text>`);

      /* core-level label, legend, panel letter */
      let cornerRows = { tl: 0, tr: 0, bl: 0, br: 0 };
      const corner = (pos, text, size, weight, color) => {
        const right = pos.endsWith('r'), bottom = pos.startsWith('b');
        const n = cornerRows[pos]++;
        const x = right ? px + plotW - 4 : px + 4;
        const y = bottom ? py + plotH - 4 - n * size * 1.35 : py + size + 3 + n * size * 1.35;
        out.push(`<text x="${f2(x)}" y="${f2(y)}" font-size="${size}" text-anchor="${right ? 'end' : 'start'}"${weight ? ` font-weight="${weight}"` : ''}${color ? ` fill="${color}"` : ''} stroke="#ffffff" stroke-width="${f2(size * 0.22)}" stroke-linejoin="round" paint-order="stroke">${text}</text>`);
      };
      if (!overlay && S.coreLabel !== 'none' && P.title) corner(S.coreLabel, rich(L(`t:${P.key}`, P.title), fsA, auto), fsA, '', '');
      if (legendItems.length) {
        const pos = S.legend, rh = fsG * 1.45, w = legendW(legendItems), h = legendItems.length * rh;
        const right = pos === 'tr' || pos === 'br', bottom = pos === 'bl' || pos === 'br';
        const x0 = pos === 'out' ? px + plotW + 6 + (S.legendFrame ? legPad : 0) : right ? px + plotW - 4 - legPad - w : px + 4 + legPad;
        const y0 = pos === 'out' ? py + (S.legendFrame ? legPad : 1)
          : bottom ? py + plotH - 4 - legPad - h : py + 3 + legPad + (cornerRows[pos] || 0) * fsA * 1.35;
        const g = [];
        if (S.legendFrame) g.push(`<rect x="${f2(x0 - legPad)}" y="${f2(y0 - legPad)}" width="${f2(w + 2 * legPad)}" height="${f2(h + 2 * legPad)}" fill="#ffffff" stroke="#000" stroke-width="0.4"/>`);
        legendItems.forEach((it, i) => {
          const cyy = y0 + i * rh + rh / 2, xa = x0, xb = x0 + legSw, xm = (xa + xb) / 2;
          if (it.kind === 'dot') g.push(`<path d="M${f2(xm - 3)} ${f2(cyy)}h0M${f2(xm)} ${f2(cyy)}h0M${f2(xm + 3)} ${f2(cyy)}h0" stroke="${it.color}" stroke-width="${num(S.dotSize, 1.5)}" stroke-linecap="round"/>`);
          else if (it.kind === 'open') g.push(`<circle cx="${f2(xm)}" cy="${f2(cyy)}" r="${f2(num(S.dotSize, 1.5) / 2 + 0.3)}" fill="none" stroke="${it.color}" stroke-width="0.4"/>`);
          else if (it.kind === 'fill') g.push(`<rect x="${f2(xa + 1)}" y="${f2(cyy - fsG * 0.35)}" width="${f2(legSw - 2)}" height="${f2(fsG * 0.7)}" fill="${it.color}" fill-opacity="${num(S.fillAlpha, 0.3)}" stroke="${it.color}" stroke-width="${num(S.lwComp, 0.6)}"/>`);
          else g.push(`<line x1="${f2(xa)}" y1="${f2(cyy)}" x2="${f2(xb)}" y2="${f2(cyy)}" stroke="${it.color}" stroke-width="${it.lw || (it.kind === 'dash' ? num(S.lwComp, 0.6) : num(S.lwData, 0.6) + 0.2)}"${it.kind === 'dash' ? ' stroke-dasharray="3,2"' : ''}/>`);
          g.push(`<text x="${f2(xb + legGap)}" y="${f2(cyy + fsG * 0.35)}" font-size="${fsG}">${rich(it.label, fsG, auto)}</text>`);
        });
        out.push(`<g class="legend">${g.join('')}</g>`);
      }
      if (S.panelLetters && !overlay) {
        out.push(`<text x="${f2(px - mL * 0.55)}" y="${f2(cy + mT - 3)}" font-size="${fsP}" font-weight="700">${esc(letters(idx))}</text>`);
      }
    };

    if (overlay) drawPanel(0, 0, 0, panels, legendSets[0]);
    else panels.forEach((P, i) => drawPanel((i % cols) * cellW, Math.floor(i / cols) * cellH, i, [P], legendSets[i]));
    out.push('</g>');
    void showTop;

    const svg = [`<svg xmlns="http://www.w3.org/2000/svg" width="${(W / PT).toFixed(3)}in" height="${(H / PT).toFixed(3)}in" viewBox="0 0 ${f2(W)} ${f2(H)}">`,
      defs.length ? `<defs>${defs.join('')}</defs>` : '',
      S.transparent ? '' : `<rect width="${f2(W)}" height="${f2(H)}" fill="#ffffff"/>`,
      out.join('\n'), '</svg>'].join('\n');
    return { svg, widthIn: W / PT, heightIn: H / PT };
  }

  /* ---------- PNG with DPI ---------- */
  const CRC_TABLE = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  function crc32(bytes) { let c = 0xffffffff; for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }
  /** Insert a pHYs chunk (pixels per metre) right after IHDR so image tools and journals read the intended resolution. */
  function setPngDpi(bytes, dpi) {
    const ppm = Math.round(dpi / 0.0254), chunk = new Uint8Array(21), dv = new DataView(chunk.buffer);
    dv.setUint32(0, 9); chunk.set([0x70, 0x48, 0x59, 0x73], 4);
    dv.setUint32(8, ppm); dv.setUint32(12, ppm); chunk[16] = 1;
    dv.setUint32(17, crc32(chunk.subarray(4, 17)));
    const at = 8 + 25; // signature + IHDR (4 len + 4 type + 13 data + 4 crc)
    const outB = new Uint8Array(bytes.length + chunk.length);
    outB.set(bytes.subarray(0, at), 0); outB.set(chunk, at); outB.set(bytes.subarray(at), at + chunk.length);
    return outB;
  }
  async function svgToPng(svg, widthIn, heightIn, dpi) {
    const wPx = Math.round(widthIn * dpi), hPx = Math.round(heightIn * dpi);
    const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }));
    try {
      const img = new Image();
      await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error('Could not rasterise the figure')); img.src = url; });
      const cv = document.createElement('canvas'); cv.width = wPx; cv.height = hPx;
      const c = cv.getContext('2d'); c.drawImage(img, 0, 0, wPx, hPx);
      const blob = await new Promise((r) => cv.toBlob(r, 'image/png'));
      const bytes = new Uint8Array(await blob.arrayBuffer());
      return new Blob([setPngDpi(bytes, dpi)], { type: 'image/png' });
    } finally { URL.revokeObjectURL(url); }
  }
  function download(name, blob) {
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  function printPdf(svg, widthIn, heightIn) {
    const w = window.open('', '_blank', 'width=900,height=700');
    if (!w) throw new Error('Allow pop-ups for this page, then try again');
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>XPS figure</title><style>@page{size:${widthIn.toFixed(3)}in ${heightIn.toFixed(3)}in;margin:0}html,body{margin:0;padding:0;background:#fff}svg{display:block}</style></head><body>${svg}</body></html>`);
    w.document.close(); w.focus();
    setTimeout(() => { try { w.print(); } catch (_) { /* user can print manually */ } }, 400);
  }

  /* ---------- dialog ---------- */
  const STORE = 'xpsplot-figure';
  const FIELDS = [
    ['Size & output', [
      ['preset', 'Journal size', 'select', JOURNALS.map((j) => [j[0], j[1]])],
      ['widthIn', 'Width (in)', 'number', { min: 1, max: 20, step: 0.05 }],
      ['heightMode', 'Height', 'select', [['auto', 'From plot aspect ratio'], ['fixed', 'Fixed height']]],
      ['aspect', 'Plot height / width', 'number', { min: 0.3, max: 2, step: 0.02 }],
      ['heightIn', 'Total height (in)', 'number', { min: 1, max: 20, step: 0.05 }],
      ['dpi', 'PNG resolution (dpi)', 'select', [[300, '300'], [600, '600'], [1200, '1200 (line art)']]],
      ['transparent', 'Transparent background', 'check']]],
    ['Panels', [
      ['layout', 'Layout', 'select', [['grid', 'Separate panels'], ['overlay', 'Stacked, offset (one panel)']]],
      ['cols', 'Columns', 'number', { min: 1, max: 4, step: 1 }],
      ['offset', 'Offset between spectra', 'number', { min: 0.05, max: 3, step: 0.05 }],
      ['panelLetters', 'Panel letters', 'check'],
      ['letterStyle', 'Letter style', 'select', [['(a)', '(a)'], ['a', 'a'], ['a)', 'a)'], ['(A)', '(A)'], ['A', 'A']]],
      ['coreLabel', 'Core-level label', 'select', [['tr', 'Top right'], ['tl', 'Top left'], ['none', 'None']]]]],
    ['Experimental data', [
      ['dataStyle', 'Style', 'select', [['dots', 'Dots'], ['open', 'Open circles'], ['line', 'Line']]],
      ['dotSize', 'Dot size (pt)', 'number', { min: 0.5, max: 5, step: 0.1 }],
      ['dataColor', 'Colour', 'color'],
      ['lwData', 'Line width (pt)', 'number', { min: 0.2, max: 3, step: 0.1 }]]],
    ['Fit', [
      ['showBg', 'Background', 'check'], ['showEnv', 'Envelope', 'check'], ['showComps', 'Components', 'check'], ['fillComps', 'Fill components', 'check'],
      ['showResidual', 'Residual strip', 'check'],
      ['resPos', 'Residual position', 'select', [['top', 'Above the spectrum'], ['bottom', 'Below the spectrum']]],
      ['peakLabels', 'Peak labels', 'select', [['name', 'Name'], ['be', 'Binding energy'], ['both', 'Name + binding energy'], ['none', 'None']]],
      ['palette', 'Colours', 'select', Object.entries(PALETTES).map(([k, v]) => [k, v.label])],
      ['lwFit', 'Envelope width (pt)', 'number', { min: 0.2, max: 3, step: 0.1 }],
      ['lwComp', 'Component width (pt)', 'number', { min: 0.2, max: 3, step: 0.1 }]]],
    ['Legend', [
      ['legend', 'Legend', 'select', [['none', 'None'], ['tl', 'Inside, top left'], ['tr', 'Inside, top right'], ['bl', 'Inside, bottom left'], ['br', 'Inside, bottom right'], ['out', 'Outside, right']]],
      ['legData', 'Experimental data', 'check'], ['legEnv', 'Fit envelope', 'check'], ['legBg', 'Background', 'check'], ['legComps', 'Components', 'check'],
      ['legendInfo', 'Component details', 'select', [['name', 'Name'], ['be', 'Name + BE'], ['all', 'Name + BE + area %']]],
      ['legendFrame', 'Frame around legend', 'check'],
      ['fsLegend', 'Font size (pt)', 'number', { min: 4, max: 14, step: 0.5 }]]],
    ['Axes', [
      ['xRange', 'X range', 'select', [['data', 'Whole scan'], ['region', 'Fit region ± pad'], ['manual', 'Manual']]],
      ['regionPad', 'Region padding (eV)', 'number', { min: 0, max: 20, step: 0.5 }],
      ['xMin', 'X min', 'text'], ['xMax', 'X max', 'text'],
      ['yTicks', 'Y tick labels', 'select', [['none', 'Hidden (arbitrary units)'], ['auto', 'Shown']]],
      ['normalize', 'Normalise intensity', 'select', [['none', 'No'], ['max', 'To maximum'], ['minmax', 'Min–max (0–1)']]],
      ['minorTicks', 'Minor ticks', 'check'], ['mirrorTicks', 'Ticks on all four sides', 'check'], ['ticksIn', 'Ticks point inward', 'check'],
      ['lwAxis', 'Axis line width (pt)', 'number', { min: 0.2, max: 2, step: 0.1 }],
      ['xLabel', 'X title (blank = auto)', 'text'], ['yLabel', 'Y title (blank = auto)', 'text']]],
    ['Text', [
      ['font', 'Font', 'select', Object.keys(FONTS).map((k) => [k, k])],
      ['fsAxis', 'Axis title (pt)', 'number', { min: 4, max: 16, step: 0.5 }], ['fsTick', 'Tick labels (pt)', 'number', { min: 4, max: 14, step: 0.5 }],
      ['fsLabel', 'Peak labels (pt)', 'number', { min: 4, max: 14, step: 0.5 }], ['fsPanel', 'Panel letters (pt)', 'number', { min: 5, max: 18, step: 0.5 }],
      ['prettyNames', 'Auto sub/superscripts (2p3/2, Ti4+, TiO2)', 'check']]]
  ];

  let dlg = null;
  function loadSaved() { try { return JSON.parse(localStorage.getItem(STORE) || '{}'); } catch (_) { return {}; } }

  function open(app) {
    const blocks = app.state.blocks;
    if (!blocks.length) return app.toast('Open or load a spectrum first', true);
    const spec = Object.assign({}, DEFAULTS, loadSaved());
    spec.labels = Object.assign({}, spec.labels || {});
    const ctxOf = () => ({ useKE: !!app.state.useKE, reverseBE: app.state.reverseBE !== false, regionIdx: app.state.activeRegionIdx || 0 });
    let selected;
    const checked = [...(app.state.checked || [])].filter((i) => blocks[i]);
    const fitted = blocks.map((b, i) => (b.fitResult ? i : -1)).filter((i) => i >= 0);
    selected = new Set(fitted.length ? fitted.slice(0, 4) : checked.length ? checked.slice(0, 4) : [Math.max(0, app.state.activeIdx)]);

    if (dlg) dlg.remove();
    dlg = document.createElement('dialog');
    dlg.className = 'fig-dialog';
    const fieldHtml = (f) => {
      const [key, label, type, extra] = f, id = `fg_${key}`;
      if (type === 'check') return `<label class="fg-row chk"><input type="checkbox" id="${id}"> ${esc(label)}</label>`;
      if (type === 'select') return `<label class="fg-row"><span>${esc(label)}</span><select id="${id}">${extra.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('')}</select></label>`;
      if (type === 'number') return `<label class="fg-row"><span>${esc(label)}</span><input id="${id}" type="number" min="${extra.min}" max="${extra.max}" step="${extra.step}"></label>`;
      if (type === 'color') return `<label class="fg-row"><span>${esc(label)}</span><input id="${id}" type="color"></label>`;
      return `<label class="fg-row"><span>${esc(label)}</span><input id="${id}" type="text"></label>`;
    };
    dlg.innerHTML = `<form method="dialog" class="fg-box">
      <div class="fg-hdr"><b>Publication Figure</b><button type="button" class="mini" id="fgClose">✕</button></div>
      <div class="fg-body">
        <div class="fg-controls">
          <fieldset class="fg-group"><legend>Spectra (panels, in this order)</legend><div id="fgBlocks"></div></fieldset>
          ${FIELDS.map(([g, fs]) => `<fieldset class="fg-group"><legend>${esc(g)}</legend>${fs.map(fieldHtml).join('')}</fieldset>`).join('')}
          <fieldset class="fg-group"><legend>Labels</legend>
            <div class="fg-hint">Blank = default. Superscript <code>^{4+}</code>, subscript <code>_{3/2}</code>: <code>Ti^{4+} 2p_{3/2}</code> → Ti<sup>4+</sup> 2p<sub>3/2</sub>. Also works in the axis titles.</div>
            <div id="fgLabels"></div></fieldset>
        </div>
        <div class="fg-preview"><div id="fgPreview" class="fg-paper"></div><div id="fgInfo" class="muted mono"></div></div>
      </div>
      <div class="fg-actions">
        <button type="button" id="fgReset">Reset style</button>
        <span style="flex:1"></span>
        <button type="button" id="fgSvg" class="accent">Save SVG</button>
        <button type="button" id="fgPng" class="accent">Save PNG</button>
        <button type="button" id="fgPdf" class="accent">Save PDF…</button>
      </div></form>`;
    document.body.appendChild(dlg);
    const $ = (s) => dlg.querySelector(s);

    const setControls = () => {
      FIELDS.forEach(([, fs]) => fs.forEach(([key, , type]) => {
        const el = $(`#fg_${key}`); if (!el) return;
        if (type === 'check') el.checked = !!spec[key]; else el.value = spec[key] ?? '';
      }));
    };
    const readControls = () => {
      FIELDS.forEach(([, fs]) => fs.forEach(([key, , type]) => {
        const el = $(`#fg_${key}`); if (!el) return;
        if (type === 'check') spec[key] = el.checked;
        else if (type === 'number') spec[key] = num(el.value, DEFAULTS[key]);
        else if (key === 'dpi') spec[key] = parseInt(el.value, 10) || 600;
        else spec[key] = el.value;
      }));
    };
    const renderBlocks = () => {
      $('#fgBlocks').innerHTML = blocks.map((b, i) => `<label class="fg-row chk"><input type="checkbox" data-i="${i}"${selected.has(i) ? ' checked' : ''}> ${esc(b.name || `Block ${i + 1}`)}${b.fitResult ? ' <span class="muted">· fit</span>' : ''}</label>`).join('');
    };
    const keyOf = (b) => b.name || [b.element, b.transition].filter(Boolean).join(' ').trim() || '';
    const labRow = (key, title, def) => `<label class="fg-row"><span>${esc(title)}</span><input type="text" data-lab="${esc(key)}" placeholder="${esc(def)}" value="${esc(spec.labels[key] || '')}"></label>`;
    const renderLabels = () => {
      const parts = [];
      if (spec.layout !== 'overlay') parts.push(labRow('d', 'Experimental data', 'Experimental'), labRow('e', 'Fit envelope', 'Fit envelope'), labRow('b', 'Background', 'Background'));
      chosen().forEach((b) => {
        const k = keyOf(b), title = [b.element, b.transition].filter(Boolean).join(' ').trim() || k;
        parts.push(`<div class="fg-sub">${esc(b.name || title)}</div>`);
        if (spec.layout === 'overlay') parts.push(labRow(`s:${k}`, 'Spectrum label', k));
        else parts.push(labRow(`t:${k}`, 'Panel title', title));
        const comps = (b.fitResult && b.fitResult.components) || (spec.layout !== 'overlay' && b.components) || [];
        if (spec.layout !== 'overlay') comps.forEach((c) => parts.push(labRow(`c:${k}:${c.name}`, `Peak "${c.name}"`, c.name)));
      });
      $('#fgLabels').innerHTML = parts.join('');
    };
    const syncVisibility = () => {
      const show = (key, on) => { const el = $(`#fg_${key}`); if (el) el.closest('.fg-row').style.display = on ? '' : 'none'; };
      show('widthIn', spec.preset === 'custom'); show('aspect', spec.heightMode === 'auto'); show('heightIn', spec.heightMode === 'fixed');
      show('cols', spec.layout === 'grid'); show('offset', spec.layout === 'overlay');
      show('regionPad', spec.xRange === 'region'); show('xMin', spec.xRange === 'manual'); show('xMax', spec.xRange === 'manual');
      ['legendInfo', 'legData', 'legEnv', 'legBg', 'legComps', 'legendFrame', 'fsLegend'].forEach((k) => show(k, spec.legend !== 'none')); show('dotSize', spec.dataStyle !== 'line'); show('letterStyle', !!spec.panelLetters);
    };
    let current = null, timer = null;
    const chosen = () => [...selected].sort((a, b) => a - b).map((i) => blocks[i]);
    const refresh = () => {
      const j = JOURNALS.find((x) => x[0] === spec.preset);
      if (j && j[2]) spec.widthIn = +j[2].toFixed(3);
      if (j && j[2]) { const el = $('#fg_widthIn'); if (el) el.value = spec.widthIn; }
      syncVisibility();
      current = build(spec, chosen(), ctxOf());
      const prev = current.svg.replace(/width="[^"]*in" height="[^"]*in"/, 'width="100%"');
      $('#fgPreview').innerHTML = prev;
      $('#fgPreview').style.maxWidth = `${Math.round(current.widthIn * 150)}px`;
      $('#fgInfo').textContent = `${current.widthIn.toFixed(2)} × ${current.heightIn.toFixed(2)} in (${(current.widthIn * 25.4).toFixed(0)} × ${(current.heightIn * 25.4).toFixed(0)} mm) · ${Math.round(current.widthIn * spec.dpi)} × ${Math.round(current.heightIn * spec.dpi)} px at ${spec.dpi} dpi · preview not to scale`;
      const keep = Object.assign({}, spec); localStorage.setItem(STORE, JSON.stringify(keep));
    };
    const schedule = () => { clearTimeout(timer); timer = setTimeout(refresh, 90); };

    setControls(); renderBlocks(); renderLabels(); refresh();
    dlg.addEventListener('input', (e) => {
      const ds = e.target.dataset || {};
      if (ds.lab !== undefined) { const v = e.target.value; if (v.trim()) spec.labels[ds.lab] = v; else delete spec.labels[ds.lab]; schedule(); return; }
      if (ds.i !== undefined) return;
      readControls(); schedule();
    });
    dlg.addEventListener('change', (e) => {
      const ds = e.target.dataset || {};
      if (ds.lab !== undefined) return;
      if (ds.i !== undefined) {
        const i = +ds.i; if (e.target.checked) selected.add(i); else selected.delete(i); renderLabels(); schedule(); return;
      }
      const relabel = e.target.id === 'fg_layout';
      readControls(); if (relabel) renderLabels(); schedule();
    });
    const stem = () => { const b = chosen()[0]; return ((b && (b.name || b.element)) || 'xps-figure').replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 40) + (chosen().length > 1 ? '_figure' : ''); };
    $('#fgClose').addEventListener('click', () => dlg.close());
    $('#fgReset').addEventListener('click', () => { const labels = spec.labels; Object.assign(spec, DEFAULTS); spec.labels = labels; setControls(); refresh(); });
    $('#fgSvg').addEventListener('click', () => { readControls(); refresh(); download(`${stem()}.svg`, new Blob([current.svg], { type: 'image/svg+xml' })); });
    $('#fgPng').addEventListener('click', async () => {
      readControls(); refresh();
      try { download(`${stem()}_${spec.dpi}dpi.png`, await svgToPng(current.svg, current.widthIn, current.heightIn, spec.dpi)); }
      catch (err) { app.toast(err.message, true); }
    });
    $('#fgPdf').addEventListener('click', () => {
      readControls(); refresh();
      try { printPdf(current.svg, current.widthIn, current.heightIn); app.toast('In the print dialog choose "Save as PDF", margins None, scale 100%'); }
      catch (err) { app.toast(err.message, true); }
    });
    dlg.addEventListener('close', () => { dlg.remove(); dlg = null; });
    dlg.showModal();
  }

  window.XPSFigure = { build, open, DEFAULTS, JOURNALS, PALETTES, setPngDpi, makeTicks, rich };
})();
