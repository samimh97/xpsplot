/* XPS Plot Browser Pyodide Bridge — Enables serverless GitHub Pages execution using WebAssembly Python (numpy, scipy, olefile) */
(function () {
  'use strict';

  const PYODIDE_CDN = 'https://cdn.jsdelivr.net/pyodide/v0.27.4/full/';
  let bootPromise = null;
  let pyodide = null;

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      if (document.querySelector(`script[src="${src}"]`)) return resolve();
      const s = document.createElement('script');
      s.src = src;
      s.async = true;
      s.onload = resolve;
      s.onerror = () => reject(new Error(`Failed to load ${src}`));
      document.head.appendChild(s);
    });
  }

  async function boot(onStatus) {
    if (pyodide) return pyodide;
    if (bootPromise) return bootPromise;

    bootPromise = (async () => {
      if (onStatus) onStatus('Loading WebAssembly Python runtime…');
      await loadScript(PYODIDE_CDN + 'pyodide.js');
      const py = await window.loadPyodide({ indexURL: PYODIDE_CDN });

      if (onStatus) onStatus('Loading numpy, scipy & olefile packages (~10s first visit)…');
      await py.loadPackage(['numpy', 'scipy', 'micropip']);
      try {
        await py.runPythonAsync('import micropip; await micropip.install("olefile")');
      } catch (e) {
        console.warn('olefile install skipped:', e);
      }

      if (onStatus) onStatus('Mounting XPS Plot database & analysis modules…');
      const files = [
        'data/elements.json',
        'data/compounds.json',
        'backend/__init__.py',
        'backend/xps_db.py',
        'backend/xps_engine.py',
        'backend/parsers.py',
        'xpslab.py'
      ];
      py.FS.mkdirTree('/xpslab/data');
      py.FS.mkdirTree('/xpslab/backend');

      const fetched = await Promise.all(
        files.map(async (rel) => {
          const res = await fetch(`./${rel}`);
          if (!res.ok) throw new Error(`Failed to fetch ${rel} (${res.status})`);
          return [rel, await res.text()];
        })
      );
      for (const [rel, text] of fetched) {
        py.FS.writeFile(`/xpslab/${rel}`, text, { encoding: 'utf8' });
      }

      await py.runPythonAsync(`
import sys, json, base64
import numpy as np
if '/xpslab' not in sys.path:
    sys.path.insert(0, '/xpslab')

from backend.parsers import batch_convert_b64_payload, export_vamas, parse_xps_file
from backend.xps_db import lookup_rsf, query_database
from backend.xps_engine import (
    compute_background,
    fit_components,
    pca_svd_denoise,
    process_spectrum,
    quantify,
)
from xpslab import _generate_demo

def _xps_dispatch(method, path, qs_json, body_json):
    qs = json.loads(qs_json) if qs_json else {}
    body = json.loads(body_json) if body_json else {}

    if path == '/api/health':
        return json.dumps({'ok': True, 'initial_file': None, 'mode': 'pyodide'})

    if path == '/api/database':
        be_s = qs.get('be', '')
        tol_s = qs.get('tol', '1.5')
        return json.dumps(query_database(
            q=qs.get('q', ''),
            category=qs.get('category', ''),
            element=qs.get('element', ''),
            be=float(be_s) if str(be_s).strip() else None,
            tol=float(tol_s) if str(tol_s).strip() else 1.5,
            source=qs.get('source', 'Al'),
        ))

    if path == '/api/rsf':
        return json.dumps({'match': lookup_rsf(qs.get('element', ''), qs.get('orbital', ''), qs.get('source', 'Al'))})

    if path == '/api/demo':
        return json.dumps(_generate_demo(qs.get('name', 'tio2_defect')))

    if path == '/api/import':
        if body.get('path'):
            raise ValueError('Local filesystem paths require the desktop server. Use Open Files or drag-and-drop instead.')
        raw = base64.b64decode(body['data_b64'])
        return json.dumps(parse_xps_file(raw, body['filename'], selected_stream=body.get('selected_stream')))

    if path == '/api/background':
        idx, xr, bg = compute_background(
            body['x_be'], body['y'],
            method=body.get('method', 'Shirley'),
            e_start=body.get('e_start'),
            e_end=body.get('e_end'),
            avg_width=body.get('avg_width', 1),
            params=body.get('params'),
        )
        y_sub = np.asarray(body['y'], dtype=float)[idx] - bg
        order = np.argsort(xr)
        trapz = getattr(np, 'trapezoid', None) or np.trapz
        area = float(trapz(y_sub[order], xr[order]))
        return json.dumps({'indices': idx.tolist(), 'x': xr.tolist(), 'bg': bg.tolist(), 'area': area})

    if path == '/api/fit':
        return json.dumps(fit_components(
            body['x_be'], body['y'], body['bg'], body['region_indices'], body['components'],
            evaluate_only=bool(body.get('evaluate_only', False)),
        ))

    if path == '/api/quantify':
        return json.dumps(quantify(
            body['items'],
            hv=float(body.get('hv', 1486.6)),
            tx_exponent=float(body.get('tx_exponent', 0.0)),
            eal_exponent=float(body.get('eal_exponent', -0.6)),
            use_eal=bool(body.get('use_eal', True)),
        ))

    if path == '/api/process':
        return json.dumps(process_spectrum(body['x_be'], body['y'], op=body['op'], params=body.get('params')))

    if path == '/api/pca':
        return json.dumps(pca_svd_denoise(body['matrix'], n_factors=body.get('n_factors', 2)))

    if path == '/api/export/vms':
        vms_bytes = export_vamas(body['blocks'])
        return '__B64__:' + base64.b64encode(vms_bytes).decode('ascii')

    if path == '/api/batch/vms':
        return json.dumps(batch_convert_b64_payload(body.get('files'), combine=bool(body.get('combine', True))))

    raise ValueError(f'Unknown endpoint: {path}')
`);
      pyodide = py;
      return pyodide;
    })();

    return bootPromise;
  }

  async function call(path, body, onStatus) {
    const py = await boot(onStatus);
    const u = new URL(path, 'http://local');
    const qsObj = {};
    u.searchParams.forEach((v, k) => { qsObj[k] = v; });
    const dispatch = py.globals.get('_xps_dispatch');
    try {
      const out = dispatch(
        body !== undefined ? 'POST' : 'GET',
        u.pathname,
        JSON.stringify(qsObj),
        body !== undefined ? JSON.stringify(body) : '{}'
      );
      if (typeof out === 'string' && out.startsWith('__B64__:')) {
        const bin = atob(out.slice(8));
        const arr = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
        return new Blob([arr], { type: 'text/plain; charset=latin1' });
      }
      return JSON.parse(out);
    } finally {
      if (dispatch && typeof dispatch.destroy === 'function') dispatch.destroy();
    }
  }

  window.XPSPyodideBridge = { boot, call };
})();
