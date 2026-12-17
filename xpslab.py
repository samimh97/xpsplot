#!/usr/bin/env python3
"""XPS Plot — XPS analysis workstation server & CLI launcher."""

import argparse
import base64
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import threading
from urllib.parse import parse_qs, urlparse, urlsplit
import webbrowser

import numpy as np

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.parsers import (
    BATCH_XPS_EXTENSIONS,
    batch_convert_b64_payload,
    batch_convert_to_vamas,
    export_vamas,
    parse_xps_file,
)
from backend.xps_db import lookup_rsf, query_database
from backend.xps_engine import (
    compute_background,
    evaluate_lineshape,
    fit_components,
    pca_svd_denoise,
    process_spectrum,
    quantify,
)


# Opening a file by its path on the machine that runs the server is a desktop convenience. It is only
# enabled when the server listens on the loopback interface (never on a public host), only for XPS data
# extensions, and only for requests whose Host header is a loopback name (blocks DNS-rebinding pages).
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
LOCAL_PATH_EXTENSIONS = {
    ".vms", ".vgd", ".vgp", ".avg", ".spe",
    ".txt", ".xy", ".csv", ".tsv", ".dat", ".asc", ".kal", ".pxt", ".json",
}


def _make_c1s_block(rng, charge_shift=0.80, sample_name="Sample"):
    """Synthesize a realistic adventitious C 1s calibration spectrum (C-C, C-O, C=O, O-C=O)."""
    x = np.linspace(296.0, 280.0, 321)
    y = np.full_like(x, 850.0)
    y += 16000.0 * evaluate_lineshape(x, 284.8 + charge_shift, 1.20, "GL(30)")  # C-C / C-H
    y += 4200.0 * evaluate_lineshape(x, 286.3 + charge_shift, 1.30, "GL(30)")   # C-O
    y += 1800.0 * evaluate_lineshape(x, 287.8 + charge_shift, 1.35, "GL(30)")   # C=O
    y += 2400.0 * evaluate_lineshape(x, 288.9 + charge_shift, 1.35, "GL(30)")   # O-C=O
    cum = np.cumsum(np.maximum(y - 850.0, 0.0)[::-1])[::-1]
    y += 1400.0 * (cum / max(cum[0], 1.0))
    y += rng.normal(0.0, np.sqrt(np.maximum(y, 1.0)) * 0.45)
    return {
        "name": "C 1s (Adventitious Carbon)",
        "element": "C",
        "transition": "1s",
        "hv": 1486.6,
        "pass_energy": 20.0,
        "dwell_time": 0.1,
        "sweeps": 5,
        "scan_mode": "FAT",
        "source_format": "demo",
        "x_be": x.tolist(),
        "x_ke": (1486.6 - x).tolist(),
        "y": y.tolist(),
        "regions": [],
        "components": [],
        "metadata": {"sample": sample_name},
    }


def _generate_demo(name):
    rng = np.random.default_rng(42)

    if name == "tio2_defect":
        # Ti 2p mixed TiO2 (Ti4+) + Ti2O3 (Ti3+) + O 1s + C 1s with realistic +0.80 eV charging
        chg = 0.80
        x = np.linspace(470.0, 452.0, 361)
        y = np.full_like(x, 1200.0)
        # Ti4+ doublet (458.7, +5.72 eV, 2:1)
        y += 18000.0 * evaluate_lineshape(x, 458.7 + chg, 1.1, "GL(30)")
        y += 9000.0 * evaluate_lineshape(x, 464.42 + chg, 1.8, "GL(30)")
        # Ti3+ defect doublet (457.0, +5.6 eV, 2:1)
        y += 4500.0 * evaluate_lineshape(x, 457.0 + chg, 1.3, "GL(30)")
        y += 2250.0 * evaluate_lineshape(x, 462.6 + chg, 1.7, "GL(30)")
        # Shirley-like step
        cum = np.cumsum(np.maximum(y - 1200.0, 0.0)[::-1])[::-1]
        y += 3200.0 * (cum / max(cum[0], 1.0))
        y += rng.normal(0.0, np.sqrt(np.maximum(y, 1.0)) * 0.45)

        o1s_x = np.linspace(538.0, 526.0, 241)
        o1s_y = np.full_like(o1s_x, 900.0)
        o1s_y += 24000.0 * evaluate_lineshape(o1s_x, 530.0 + chg, 1.15, "GL(30)")
        o1s_y += 6500.0 * evaluate_lineshape(o1s_x, 531.5 + chg, 1.35, "GL(30)")
        cum_o = np.cumsum(np.maximum(o1s_y - 900.0, 0.0)[::-1])[::-1]
        o1s_y += 2100.0 * (cum_o / max(cum_o[0], 1.0))
        o1s_y += rng.normal(0.0, np.sqrt(np.maximum(o1s_y, 1.0)) * 0.45)

        c1s_blk = _make_c1s_block(rng, charge_shift=chg, sample_name="Reduced TiO2-x (+0.80 eV charged)")

        return {
            "format": "demo",
            "blocks": [
                {
                    "name": "Ti 2p (TiO2 + Ti3+ defect)",
                    "element": "Ti",
                    "transition": "2p",
                    "hv": 1486.6,
                    "pass_energy": 20.0,
                    "dwell_time": 0.1,
                    "sweeps": 10,
                    "scan_mode": "FAT",
                    "source_format": "demo",
                    "x_be": x.tolist(),
                    "x_ke": (1486.6 - x).tolist(),
                    "y": y.tolist(),
                    "regions": [],
                    "components": [],
                    "metadata": {"sample": "Reduced TiO2-x (+0.80 eV charged)"},
                },
                {
                    "name": "O 1s (Lattice O2- + Vacancy/OH)",
                    "element": "O",
                    "transition": "1s",
                    "hv": 1486.6,
                    "pass_energy": 20.0,
                    "dwell_time": 0.1,
                    "sweeps": 5,
                    "scan_mode": "FAT",
                    "source_format": "demo",
                    "x_be": o1s_x.tolist(),
                    "x_ke": (1486.6 - o1s_x).tolist(),
                    "y": o1s_y.tolist(),
                    "regions": [],
                    "components": [],
                    "metadata": {"sample": "Reduced TiO2-x (+0.80 eV charged)"},
                },
                c1s_blk,
            ],
        }

    if name == "mo_oxide":
        # Optional: point XPSLAB_MO3D_VMS at a real Mo 3d VAMAS file to use it instead of the synthetic spectrum.
        casa_env = os.environ.get("XPSLAB_MO3D_VMS", "").strip()
        casa_mo = Path(casa_env).expanduser() if casa_env else None
        if casa_mo is not None and casa_mo.is_file():
            return parse_xps_file(casa_mo.read_bytes(), casa_mo.name)
        x = np.linspace(240.0, 224.0, 321)
        y = 800.0 + 14000.0 * evaluate_lineshape(x, 232.6, 1.0, "GL(30)") + 9333.0 * evaluate_lineshape(x, 235.73, 1.0, "GL(30)")
        y += 6000.0 * evaluate_lineshape(x, 229.4, 1.0, "LA(1.5,2.4,60)") + 4000.0 * evaluate_lineshape(x, 232.55, 1.0, "LA(1.5,2.4,60)")
        y += rng.normal(0.0, 35.0, size=x.size)
        return {
            "format": "demo",
            "blocks": [{
                "name": "Mo 3d (MoO3 + MoO2)",
                "element": "Mo",
                "transition": "3d",
                "hv": 1486.6,
                "pass_energy": 20.0,
                "dwell_time": 0.1,
                "sweeps": 5,
                "scan_mode": "FAT",
                "source_format": "demo",
                "x_be": x.tolist(),
                "x_ke": (1486.6 - x).tolist(),
                "y": y.tolist(),
                "regions": [],
                "components": [],
                "metadata": {"sample": "MoOx film"},
            }],
        }

    # CuO + Cu2O Cu 2p with shake-up satellites + C 1s (+0.65 eV charging)
    cu_chg = 0.65
    x = np.linspace(965.0, 926.0, 391)
    y = np.full_like(x, 1500.0)
    y += 16000.0 * evaluate_lineshape(x, 933.7 + cu_chg, 1.7, "GL(35)")
    y += 8000.0 * evaluate_lineshape(x, 953.5 + cu_chg, 1.8, "GL(35)")
    # Cu2+ shake-up satellites
    y += 6200.0 * evaluate_lineshape(x, 941.6 + cu_chg, 2.8, "GL(20)")
    y += 3800.0 * evaluate_lineshape(x, 943.8 + cu_chg, 2.0, "GL(20)")
    y += 3100.0 * evaluate_lineshape(x, 962.2 + cu_chg, 2.8, "GL(20)")
    # Cu2O component
    y += 5500.0 * evaluate_lineshape(x, 932.4 + cu_chg, 1.1, "GL(30)")
    y += 2750.0 * evaluate_lineshape(x, 952.2 + cu_chg, 1.2, "GL(30)")
    cum = np.cumsum(np.maximum(y - 1500.0, 0.0)[::-1])[::-1]
    y += 3800.0 * (cum / max(cum[0], 1.0))
    y += rng.normal(0.0, np.sqrt(np.maximum(y, 1.0)) * 0.45)
    c1s_cu = _make_c1s_block(rng, charge_shift=cu_chg, sample_name="Mixed CuO/Cu2O (+0.65 eV charged)")
    return {
        "format": "demo",
        "blocks": [
            {
                "name": "Cu 2p (CuO + Cu2O + Satellites)",
                "element": "Cu",
                "transition": "2p",
                "hv": 1486.6,
                "pass_energy": 20.0,
                "dwell_time": 0.1,
                "sweeps": 8,
                "scan_mode": "FAT",
                "source_format": "demo",
                "x_be": x.tolist(),
                "x_ke": (1486.6 - x).tolist(),
                "y": y.tolist(),
                "regions": [],
                "components": [],
                "metadata": {"sample": "Mixed CuO/Cu2O (+0.65 eV charged)"},
            },
            c1s_cu,
        ],
    }


class XPSLabHandler(SimpleHTTPRequestHandler):
    initial_file = None
    allow_local_paths = False  # set by main() only for a loopback-only server

    def _host_is_loopback(self):
        host = (self.headers.get("Host") or "").strip()
        try:
            name = urlsplit("//" + host).hostname
        except ValueError:
            return False
        return (name or "").lower() in LOOPBACK_HOSTS

    def _resolve_local_path(self, raw_path):
        if not self.allow_local_paths:
            raise PermissionError("Opening files by server path is disabled on this host. Use Open Files or drag and drop instead.")
        if not self._host_is_loopback():
            raise PermissionError("Opening files by path is only allowed from http://localhost or http://127.0.0.1.")
        p = Path(raw_path).expanduser().resolve()
        if str(p) != self.initial_file and p.suffix.lower() not in LOCAL_PATH_EXTENSIONS:
            raise PermissionError("Only XPS data files can be opened by path (" + ", ".join(sorted(LOCAL_PATH_EXTENSIONS)) + ").")
        if not p.is_file():
            raise ValueError(f"File not found: {p}")
        return p

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data, content_type, filename=None):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 100 * 1024 * 1024:
            raise ValueError("Invalid request body size")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        try:
            if parsed.path == "/api/health":
                return self._send_json({
                    "ok": True,
                    "initial_file": self.initial_file if self.allow_local_paths else None,
                    "local_paths": bool(self.allow_local_paths),
                })

            if parsed.path == "/api/database":
                q = qs.get("q", [""])[0]
                cat = qs.get("category", [""])[0]
                elem = qs.get("element", [""])[0]
                be_s = qs.get("be", [""])[0]
                tol_s = qs.get("tol", ["1.5"])[0]
                src = qs.get("source", ["Al"])[0]
                be_val = float(be_s) if be_s.strip() else None
                tol_val = float(tol_s) if tol_s.strip() else 1.5
                return self._send_json(
                    query_database(q=q, category=cat, element=elem, be=be_val, tol=tol_val, source=src)
                )

            if parsed.path == "/api/rsf":
                el = qs.get("element", [""])[0]
                orb = qs.get("orbital", [""])[0]
                src = qs.get("source", ["Al"])[0]
                return self._send_json({"match": lookup_rsf(el, orb, src)})

            if parsed.path == "/api/demo":
                name = qs.get("name", ["tio2_defect"])[0]
                return self._send_json(_generate_demo(name))

            if parsed.path in ("/", "/index.html"):
                html_bytes = (ROOT / "index.html").read_bytes()
                return self._send_bytes(html_bytes, "text/html; charset=utf-8")

            if parsed.path.startswith("/web/"):
                self.path = parsed.path[4:]
            return super().do_GET()
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            body = self._read_json()

            if parsed.path == "/api/import":
                if "path" in body and body["path"]:
                    p = self._resolve_local_path(body["path"])
                    raw = p.read_bytes()
                    fname = p.name
                elif "data_b64" in body and "filename" in body:
                    raw = base64.b64decode(body["data_b64"])
                    fname = body["filename"]
                else:
                    raise ValueError("Expected filename + data_b64 or local path")
                return self._send_json(parse_xps_file(raw, fname, selected_stream=body.get("selected_stream")))

            if parsed.path == "/api/background":
                idx, xr, bg = compute_background(
                    body["x_be"],
                    body["y"],
                    method=body.get("method", "Shirley"),
                    e_start=body.get("e_start"),
                    e_end=body.get("e_end"),
                    avg_width=body.get("avg_width", 1),
                    params=body.get("params"),
                )
                y_sub = np.asarray(body["y"], dtype=float)[idx] - bg
                # Trapezoidal region area using positive BE integration
                order = np.argsort(xr)
                trapz = getattr(np, "trapezoid", None) or np.trapz
                area = float(trapz(y_sub[order], xr[order]))
                return self._send_json({
                    "indices": idx.tolist(),
                    "x": xr.tolist(),
                    "bg": bg.tolist(),
                    "area": area,
                })

            if parsed.path == "/api/fit":
                res = fit_components(
                    body["x_be"],
                    body["y"],
                    body["bg"],
                    body["region_indices"],
                    body["components"],
                    evaluate_only=bool(body.get("evaluate_only", False)),
                )
                return self._send_json(res)

            if parsed.path == "/api/quantify":
                res = quantify(
                    body["items"],
                    hv=float(body.get("hv", 1486.6)),
                    tx_exponent=float(body.get("tx_exponent", 0.0)),
                    eal_exponent=float(body.get("eal_exponent", -0.6)),
                    use_eal=bool(body.get("use_eal", True)),
                )
                return self._send_json(res)

            if parsed.path == "/api/process":
                res = process_spectrum(
                    body["x_be"],
                    body["y"],
                    op=body["op"],
                    params=body.get("params"),
                )
                return self._send_json(res)

            if parsed.path == "/api/pca":
                res = pca_svd_denoise(body["matrix"], n_factors=body.get("n_factors", 2))
                return self._send_json(res)

            if parsed.path == "/api/export/vms":
                vms_bytes = export_vamas(body["blocks"])
                return self._send_bytes(vms_bytes, "text/plain; charset=latin1", filename="xpsplot-export.vms")

            if parsed.path == "/api/batch/vms":
                res = batch_convert_b64_payload(body.get("files"), combine=bool(body.get("combine", True)))
                return self._send_json(res)

            return self._send_json({"error": f"Unknown endpoint: {parsed.path}"}, status=HTTPStatus.NOT_FOUND)
        except PermissionError as exc:
            return self._send_json({"error": str(exc)}, status=HTTPStatus.FORBIDDEN)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)


def find_free_port(preferred=8740, host="127.0.0.1"):
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred


def _run_cli_batch(inputs, output_path=None, separate=False):
    """Collect .avg/.vgd/.spe/.xy files/folders and batch-convert to VAMAS (.vms)."""
    files = []
    for raw_arg in inputs:
        p = Path(raw_arg).expanduser().resolve()
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in BATCH_XPS_EXTENSIONS:
                    files.append((str(f.relative_to(p)), f.read_bytes()))
        elif p.is_file():
            files.append((p.name, p.read_bytes()))
    if not files:
        raise SystemExit("No supported XPS files (.avg, .vgd, .vgp, .spe, .txt, .xy) found for --batch")

    if separate:
        out_dir = Path(output_path or "vms_converted").expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        converted = 0
        for rel_name, raw_bytes in files:
            try:
                parsed = parse_xps_file(raw_bytes, rel_name)
                if not parsed.get("blocks"):
                    continue
                target = out_dir / (Path(rel_name).stem + ".vms")
                target.write_bytes(export_vamas(parsed["blocks"]))
                converted += 1
            except Exception as exc:
                print(f"Skipped {rel_name}: {exc}", file=sys.stderr)
        print(f"Converted {converted} file(s) to separate .vms files in {out_dir}")
        return

    res = batch_convert_to_vamas(files, combine=True)
    out_file = Path(output_path or "batch-converted.vms").expanduser().resolve()
    out_file.write_bytes(res["content_bytes"])
    print(f"Converted {res['files_converted']} file(s) ({len(res['blocks'])} blocks) -> {out_file}")
    for err in res["errors"]:
        print(f"Skipped {err['file']}: {err['error']}", file=sys.stderr)


def main():
    env_port = os.environ.get("PORT")
    default_host = os.environ.get("XPSLAB_HOST") or ("0.0.0.0" if env_port else "127.0.0.1")
    default_port = int(env_port) if env_port else 8740

    parser = argparse.ArgumentParser(description="XPS Plot — XPS analysis workstation")
    parser.add_argument("file", nargs="?", help="Optional XPS file (.vms, .vgd, .vgp, .txt, .xy, ...) to open on start")
    parser.add_argument("--batch", nargs="+", metavar="PATH", help="Batch convert files/folders (.avg, .vgd, ...) to .vms")
    parser.add_argument("-o", "--output", help="Output .vms file (or folder with --separate) for --batch")
    parser.add_argument("--separate", action="store_true", help="Write one .vms per input file instead of combining")
    parser.add_argument("--host", default=default_host, help="Bind host (default 127.0.0.1, or 0.0.0.0 if PORT is set)")
    parser.add_argument("--port", type=int, default=default_port, help="HTTP port (default $PORT or 8740)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a web browser automatically")
    args = parser.parse_args()

    if args.batch:
        _run_cli_batch(args.batch, output_path=args.output, separate=args.separate)
        return

    local_only = args.host in LOOPBACK_HOSTS and not env_port
    XPSLabHandler.allow_local_paths = local_only
    if args.file:
        if local_only:
            XPSLabHandler.initial_file = str(Path(args.file).expanduser().resolve())
        else:
            print("Note: opening a file by path is disabled when the server is not loopback-only; use Open Files in the browser.", file=sys.stderr)

    port = args.port if env_port else find_free_port(args.port, host=args.host)
    server = ThreadingHTTPServer((args.host, port), XPSLabHandler)
    display_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{display_host}:{port}"
    print(f"XPS Plot running at http://{args.host}:{port} (Ctrl+C to stop)", flush=True)

    if not args.no_browser and not env_port:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping XPS Plot.")
        server.shutdown()


if __name__ == "__main__":
    main()
