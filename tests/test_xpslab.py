"""Automated tests for XPSLab parsers, fitting engine, quantification, DB, and HTTP server."""

import http.client
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.parsers import batch_convert_to_vamas, export_vamas, parse_xps_file
from backend.xps_db import lookup_rsf, query_database
from backend.xps_engine import (
    compute_background,
    evaluate_lineshape,
    fit_components,
    pca_svd_denoise,
    process_spectrum,
    quantify,
)
from xpslab import XPSLabHandler, ThreadingHTTPServer


def _make_minimal_ole2_vgd(streams):
    """
    Build a valid minimal OLE2 Compound File Binary Format (v3, 512-byte sectors)
    containing the given root-level streams: list of (name, bytes).
    """
    sec = 512
    # Allocate stream sectors starting at sector 0
    stream_data = bytearray()
    dir_entries = []

    def pad512(b):
        rem = len(b) % sec
        return b + b"\x00" * ((sec - rem) % sec)

    # Root entry
    dir_entries.append({
        "name": "Root Entry",
        "type": 5,  # root storage
        "color": 1,
        "left": 0xFFFFFFFF,
        "right": 0xFFFFFFFF,
        "child": 1 if streams else 0xFFFFFFFF,
        "start": 0xFFFFFFFE,
        "size": 0,
    })

    cur_sector = 0
    fat = []

    for i, (name, raw) in enumerate(streams):
        # Pad stream >= 4096 bytes so it uses regular FAT sectors instead of MiniFAT
        padded_min = raw if len(raw) >= 4096 else raw + b"\x00" * (4096 - len(raw))
        n_secs = len(padded_min) // sec + (1 if len(padded_min) % sec else 0)
        start_sec = cur_sector
        for s in range(n_secs):
            fat.append(cur_sector + 1 if s < n_secs - 1 else 0xFFFFFFFE)
            cur_sector += 1
        stream_data.extend(pad512(padded_min))
        dir_entries.append({
            "name": name,
            "type": 2,  # stream
            "color": 1,
            "left": 0xFFFFFFFF,
            "right": i + 2 if i + 1 < len(streams) else 0xFFFFFFFF,
            "child": 0xFFFFFFFF,
            "start": start_sec,
            "size": len(raw),
        })

    # Directory sector (4 entries max per 512-byte sector)
    dir_sector_idx = cur_sector
    fat.append(0xFFFFFFFE)
    cur_sector += 1
    dir_bytes = bytearray(sec)
    for idx, e in enumerate(dir_entries):
        off = idx * 128
        u16 = (e["name"] + "\x00").encode("utf-16le")
        dir_bytes[off:off + len(u16)] = u16
        struct.pack_into("<HBB", dir_bytes, off + 64, len(u16), e["type"], e["color"])
        struct.pack_into("<III", dir_bytes, off + 68, e["left"], e["right"], e["child"])
        struct.pack_into("<II", dir_bytes, off + 116, e["start"], e["size"])

    # FAT sector
    fat_sector_idx = cur_sector
    fat.append(0xFFFFFFFD)  # FATSECT
    cur_sector += 1
    fat_bytes = bytearray(sec)
    for i, val in enumerate(fat):
        struct.pack_into("<I", fat_bytes, i * 4, val)
    for i in range(len(fat), 128):
        struct.pack_into("<I", fat_bytes, i * 4, 0xFFFFFFFF)

    # 512-byte OLE2 header
    hdr = bytearray(sec)
    hdr[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HH", hdr, 24, 0x003E, 0x0003)  # minor, major=3
    struct.pack_into("<HHH", hdr, 28, 0xFFFE, 9, 6)   # little-endian, 512, 64
    struct.pack_into("<III", hdr, 44, 1, dir_sector_idx, 0)  # 1 FAT sector
    struct.pack_into("<II", hdr, 56, 4096, 0xFFFFFFFE)       # mini cutoff, no minifat
    struct.pack_into("<II", hdr, 64, 0, 0xFFFFFFFE)          # no difat
    struct.pack_into("<I", hdr, 72, 0)
    struct.pack_into("<I", hdr, 76, fat_sector_idx)
    for i in range(1, 109):
        struct.pack_into("<I", hdr, 76 + i * 4, 0xFFFFFFFF)

    return bytes(hdr + stream_data + dir_bytes + fat_bytes)


class XPSLabTests(unittest.TestCase):
    def test_database_oxides_and_elements(self):
        res_all = query_database(category="oxide", limit=500)
        self.assertGreaterEqual(res_all["compound_total"], 75)
        self.assertGreater(res_all["element_total"], 1000)

        tio2 = query_database(q="TiO2", category="oxide")
        self.assertTrue(any(c["formula"] == "TiO2" and abs(c["be"] - 458.7) < 0.2 for c in tio2["compounds"]))

        by_be = query_database(be=530.0, tol=0.6, category="oxide")
        self.assertTrue(any(c["element"] == "O" and c["orbital"] == "1s" for c in by_be["compounds"]))

        rsf = lookup_rsf("Ti", "2p", "Al")
        self.assertIsNotNone(rsf)
        self.assertGreater(rsf["rsf"], 1.0)

    def test_parsers_vamas_and_roundtrip(self):
        # Unconditional VAMAS export -> parse roundtrip (works in sandbox without external fixtures)
        synth_block = {
            "name": "Ti 2p",
            "x_be": np.linspace(468.0, 454.0, 141).tolist(),
            "x_ke": (1486.6 - np.linspace(468.0, 454.0, 141)).tolist(),
            "y": (1000.0 + 3000.0 * np.exp(-0.5 * ((np.linspace(468.0, 454.0, 141) - 458.7) / 0.6) ** 2)).tolist(),
            "hv": 1486.6,
            "element": "Ti",
            "transition": "2p",
            "pass_energy": 20.0,
            "dwell_time": 0.1,
            "sweeps": 3,
            "scan_mode": "FAT",
            "regions": [{"name": "Ti 2p", "bg_type": "Shirley", "e_start": 467.0, "e_end": 455.0, "rsf": 7.81}],
            "components": [{"name": "TiO2", "lineshape": "GL(30)", "area": 3000.0, "fwhm": 1.1, "pos": 458.7, "rsf": 7.81}],
            "metadata": {"sample": "TiO2-ref"},
        }
        vms_bytes = export_vamas([synth_block])
        vms_text = vms_bytes.decode("latin1")
        self.assertIn("Casa Info Follows\r\n0\r\n0\r\n1\r\nCASA region ", vms_text)
        self.assertIn("\r\n1\r\nCASA comp ", vms_text)
        vms_parsed = parse_xps_file(vms_bytes, "synth.vms")
        self.assertEqual(vms_parsed["format"], "vamas")
        self.assertEqual(len(vms_parsed["blocks"]), 1)
        self.assertEqual(len(vms_parsed["blocks"][0]["x_be"]), 141)
        self.assertEqual(len(vms_parsed["blocks"][0]["regions"]), 1)
        self.assertEqual(len(vms_parsed["blocks"][0]["components"]), 1)

        mo_path = Path(
            "/home/samim97/Downloads/Casa2323PR1-0-20261216T194621Z-1-001/Casa2323PR1-0/CasaXPS.LBD/Lineshapes/Mo3d-Lineshapes.vms"
        )
        if mo_path.exists():
            parsed = parse_xps_file(mo_path.read_bytes(), mo_path.name)
            self.assertEqual(parsed["format"], "vamas")
            self.assertGreaterEqual(len(parsed["blocks"]), 1)
            b0 = parsed["blocks"][0]
            self.assertGreater(len(b0["x_be"]), 100)

            exported = export_vamas(parsed["blocks"][:1])
            reparsed = parse_xps_file(exported, "roundtrip.vms")
            self.assertEqual(len(reparsed["blocks"]), 1)
            self.assertEqual(len(reparsed["blocks"][0]["x_be"]), len(b0["x_be"]))

    def test_parsers_vgd_avg_spe_xy(self):
        # 1. Binary OLE2 .vgd (streams >= 4096 bytes so regular FAT sectors are used)
        y_arr = (1000.0 + 5000.0 * np.exp(-0.5 * ((np.linspace(466.0, 453.225, 512) - 458.7) / 0.5) ** 2)).astype("<f8")
        meta_txt = (
            "RegionName=Ti 2p\r\nExcitationEnergy=1486.6\r\nXStart=466.0\r\nXStep=-0.025\r\nNumPoints=512\r\nPassEnergy=20\r\n"
            + " " * 2048
        ).encode("utf-16le")
        vgd_bytes = _make_minimal_ole2_vgd([("Parameters", meta_txt), ("YData", y_arr.tobytes())])
        vgd = parse_xps_file(vgd_bytes, "tio2.vgd")
        self.assertEqual(vgd["format"], "vgd/vgp")
        self.assertEqual(len(vgd["blocks"][0]["y"]), 512)
        self.assertAlmostEqual(vgd["blocks"][0]["hv"], 1486.6, places=2)

        # 1b. Binary Thermo Avantage .vgd layout (VGData + VGSpaceAxes, skipping \x05 OLE metadata)
        vg_space = bytearray(51)
        struct.pack_into("<dd", vg_space, 30, 986.6, 0.1)  # KE start 986.6 -> BE 500.0, step +0.1
        vg_space_pad = bytes(vg_space) + b"\x00" * (4096 - len(vg_space))
        ke_vg = 986.6 + 0.1 * np.arange(521)
        be_vg = 1486.6 - ke_vg
        y_vg = (1200.0 + 30000.0 * np.exp(-0.5 * ((be_vg - 458.2) / 0.6) ** 2)).astype("<f8")
        doc_sum = (b"\xfe\xff" + b"\x01\x00\x00\x00" * 32).ljust(4096, b"\x00")
        vg_vgd = parse_xps_file(
            _make_minimal_ole2_vgd([
                ("\x05DocumentSummaryInformation", doc_sum[:4096]),
                ("VGSpaceAxes", vg_space_pad),
                ("VGData", y_vg.tobytes()),
            ]),
            "Ti2p Scan.VGD",
        )
        self.assertEqual(len(vg_vgd["blocks"]), 1)
        vb = vg_vgd["blocks"][0]
        self.assertEqual(len(vb["y"]), 521)
        self.assertAlmostEqual(vb["x_be"][int(np.argmax(vb["y"]))], 458.2, places=1)
        vb_rt = parse_xps_file(export_vamas(vg_vgd["blocks"]), "Ti2p.vms")["blocks"][0]
        self.assertAlmostEqual(vb_rt["x_be"][int(np.argmax(vb_rt["y"]))], 458.2, places=1)

        ti_vgd = Path("/home/samim97/Downloads/Ti2p Scan.VGD")
        if ti_vgd.exists():
            real_vgd = parse_xps_file(ti_vgd.read_bytes(), ti_vgd.name)
            self.assertEqual(len(real_vgd["blocks"]), 1)
            rb = real_vgd["blocks"][0]
            self.assertEqual(len(rb["x_be"]), 521)
            self.assertAlmostEqual(rb["hv"], 1486.68, places=2)
            self.assertAlmostEqual(rb["x_be"][int(np.argmax(rb["y"]))], 458.20, places=2)
            real_vms = parse_xps_file(export_vamas(real_vgd["blocks"]), "Ti2p Scan.vms")["blocks"][0]
            self.assertAlmostEqual(real_vms["x_be"][int(np.argmax(real_vms["y"]))], 458.20, places=2)

        # 2. .avg (simple + Thermo DataSpace_BatchDump $FORMAT=4)
        avg_txt = b"$TITLE=C 1s\n$XSTART=292.0\n$XSTEP=-0.1\n$PASS=20\n$DATA\n100 120 350 900 400 110\n"
        avg = parse_xps_file(avg_txt, "c1s.avg")
        self.assertEqual(len(avg["blocks"][0]["y"]), 6)

        fmt4_avg = (
            b"$FORMAT=4\n$PROPERTIES=STD\n"
            b"DS_EXT_SUPROPID_TITLE : VT_BSTR = 'O1s Scan'\n"
            b"DS_SOPROPID_ENERGY : VT_R4 = 1486.680000\n"
            b"DS_ANPROPID_PASS : VT_R4 = 50.0\n"
            b"$SPACEAXES=1\n"
            b"0= 943.680000, 0.500000, 6, ENERGY, LINEAR, 'E', 'eV', 'Energy'\n"
            b"$DATA=*\n"
            b"LIST@ 0= 100.0, 250.0, 1200.0, 4500.0\n"
            b"LIST@ 4= 900.0, 120.0\n"
        )
        avg4 = parse_xps_file(fmt4_avg, "O1s_0.avg")
        self.assertEqual(len(avg4["blocks"][0]["y"]), 6)
        self.assertAlmostEqual(avg4["blocks"][0]["hv"], 1486.68, places=2)
        self.assertAlmostEqual(avg4["blocks"][0]["pass_energy"], 50.0, places=2)

        ti_avg = Path("/home/samim97/Downloads/Ti2p Scan_0.avg")
        if ti_avg.exists():
            real_avg = parse_xps_file(ti_avg.read_bytes(), ti_avg.name)
            self.assertEqual(len(real_avg["blocks"][0]["x_be"]), 521)
            self.assertAlmostEqual(real_avg["blocks"][0]["x_be"][int(np.argmax(real_avg["blocks"][0]["y"]))], 458.20, places=2)

        # 2b. Batch conversion (DataSpace_BatchDump workflow -> combined .vms & separate .zip)
        batch_res = batch_convert_to_vamas([("c1s.avg", avg_txt), ("O1s_0.avg", fmt4_avg)], combine=True)
        self.assertEqual(batch_res["files_converted"], 2)
        self.assertEqual(len(batch_res["blocks"]), 2)
        batch_vms = parse_xps_file(batch_res["content_bytes"], "batch-converted.vms")
        self.assertEqual(len(batch_vms["blocks"]), 2)

        batch_zip = batch_convert_to_vamas([("c1s.avg", avg_txt), ("O1s_0.avg", fmt4_avg)], combine=False)
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(batch_zip["content_bytes"]), "r") as zf:
            self.assertEqual(sorted(zf.namelist()), ["O1s_0.vms", "c1s.vms"])

        # 3. .spe
        hdr = b"SOFH\nXRaySource: Al 1486.6\nSpectralRegDef: 1 1 O1s 10 -0.1 536.0\nEOFH\n"
        payload = np.linspace(100, 500, 10, dtype="<f4").tobytes()
        spe = parse_xps_file(hdr + payload, "o1s.spe")
        self.assertEqual(len(spe["blocks"][0]["y"]), 10)

        # 4. .xy / .txt
        xy_txt = b"# Binding Energy (eV), Intensity\n280.0 100\n282.0 150\n284.8 2500\n286.0 400\n290.0 110\n"
        xy = parse_xps_file(xy_txt, "sample.xy")
        self.assertEqual(xy["blocks"][0]["x_be"][0], 290.0)  # sorted BE descending

    def test_backgrounds_lineshapes_and_constrained_fit(self):
        x = np.linspace(468.0, 454.0, 281)
        # Synthesize TiO2 doublet (458.7 + 5.72 eV, area 12000 & 6000) + Shirley-like step
        p1 = 12000.0 * evaluate_lineshape(x, 458.7, 1.1, "GL(30)")
        p2 = 6000.0 * evaluate_lineshape(x, 464.42, 1.1, "GL(30)")
        sig = p1 + p2
        cum = np.cumsum(sig[::-1])[::-1]
        bg_true = 1000.0 + 1800.0 * (cum / cum[0])
        y = bg_true + sig

        idx, xr, bg_sh = compute_background(x, y, method="Shirley", e_start=468.0, e_end=454.0, avg_width=2)
        self.assertEqual(len(idx), len(x))
        self.assertLess(np.max(np.abs(bg_sh - bg_true)), 30.0)

        # Also check Tougaard & Linear run cleanly
        _, _, bg_lin = compute_background(x, y, method="Linear")
        _, _, bg_tou = compute_background(x, y, method="U 2 Tougaard")
        self.assertEqual(len(bg_lin), len(x))
        self.assertEqual(len(bg_tou), len(x))

        # Check all lineshape families normalize to ~1 (wide grid captures Lorentzian wings)
        for spec in ("GL(30)", "SGL(30)", "Voigt(30)", "LA(1.5,2.4,60)", "LF(1.5,2.4,50,60)", "DS(0.15)"):
            g = np.linspace(300.0, 620.0, 6401)
            vals = evaluate_lineshape(g, 460.0, 1.2, spec)
            area = float(np.trapezoid(vals, g))
            self.assertAlmostEqual(area, 1.0, places=2, msg=f"Normalization failed for {spec}")

        # Constrained doublet fit
        comps = [
            {"id": "c1", "name": "Ti 2p3/2", "lineshape": "GL(30)", "area": 9000.0, "pos": 458.5, "fwhm": 1.3},
            {
                "id": "c2",
                "name": "Ti 2p1/2",
                "lineshape": "GL(30)",
                "area": 4500.0,
                "pos": 464.2,
                "fwhm": 1.3,
                "constraints": {
                    "pos_ref": {"ref_id": "c1", "offset": 5.72},
                    "area_ref": {"ref_id": "c1", "ratio": 0.5},
                    "fwhm_ref": {"ref_id": "c1", "ratio": 1.0},
                },
            },
        ]
        ev = fit_components(x, y, bg_sh, idx, [
            dict(comps[0], pos_min=None, pos_max=None, fwhm_min=None, fwhm_max=None, area_min=None, area_max=None),
            comps[1],
        ], evaluate_only=True)
        self.assertEqual(len(ev["components"]), 2)
        self.assertEqual(len(ev["components"][0]["y"]), len(x))
        self.assertAlmostEqual(ev["components"][0]["pos"], 458.5, places=6)

        fit = fit_components(x, y, bg_sh, idx, [
            dict(comps[0], pos_min=None, pos_max=None, fwhm_min=None, fwhm_max=None, area_min=None, area_max=None),
            comps[1],
        ])
        self.assertGreater(fit["r2"], 0.999)
        self.assertAlmostEqual(fit["components"][0]["pos"], 458.7, places=1)
        self.assertAlmostEqual(fit["components"][1]["pos"] - fit["components"][0]["pos"], 5.72, places=3)
        self.assertAlmostEqual(fit["components"][1]["area"] / fit["components"][0]["area"], 0.5, places=3)

    def test_quantify_process_pca_and_http(self):
        q = quantify([
            {"name": "Ti 2p", "element": "Ti", "orbital": "2p", "pos": 458.7, "area": 7.91 * 1000, "rsf": 7.91, "atomic_mass": 47.867},
            {"name": "O 1s", "element": "O", "orbital": "1s", "pos": 530.0, "area": 2.93 * 2000, "rsf": 2.93, "atomic_mass": 15.999},
        ], use_eal=False)
        self.assertAlmostEqual(q["rows"][0]["at_pct"], 33.333, places=2)
        self.assertAlmostEqual(q["rows"][1]["at_pct"], 66.667, places=2)

        cal = process_spectrum([285.5, 286.0], [100, 200], "calibrate", {"shift": -0.7})
        self.assertAlmostEqual(cal["x_be"][0], 284.8, places=6)

        # C 1s peak detection & charge calibration
        cx = np.linspace(296.0, 280.0, 321)
        cy = 800.0 + 15000.0 * evaluate_lineshape(cx, 285.6, 1.2, "GL(30)") + 3500.0 * evaluate_lineshape(cx, 287.1, 1.3, "GL(30)")
        det = process_spectrum(cx, cy, "detect_peak", {"be_min": 280.0, "be_max": 298.0, "target_be": 284.8})
        self.assertAlmostEqual(det["measured_be"], 285.6, places=1)
        self.assertAlmostEqual(det["shift"], -0.8, places=1)

        mat = np.array([
            [10.0, 20.0, 30.0, 40.0],
            [20.0, 40.0, 60.0, 80.0],
            [30.0, 60.0, 90.0, 120.0],
        ])
        pca = pca_svd_denoise(mat, n_factors=1)
        self.assertAlmostEqual(pca["variance_explained"], 1.0, places=6)

        # HTTP server smoke check
        srv = ThreadingHTTPServer(("127.0.0.1", 0), XPSLabHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/database?q=Fe3O4&category=oxide") as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(len(data["compounds"]), 1)
            req = Request(
                f"http://127.0.0.1:{port}/api/demo?name=tio2_defect",
                method="GET",
            )
            with urlopen(req) as resp:
                demo = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(demo["blocks"]), 3)
                self.assertEqual(demo["blocks"][2]["element"], "C")
        finally:
            srv.shutdown()
            srv.server_close()


class LocalPathImportTests(unittest.TestCase):
    """/api/import {"path": ...} must only work on a loopback-only server, for XPS extensions, with a loopback Host header."""

    @staticmethod
    def _serve(handler):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv

    @staticmethod
    def _post(port, body, host=None, route="/api/import"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if host is not None:
            headers["Host"] = host
        conn.request("POST", route, json.dumps(body), headers)
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return resp.status, data

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.spectrum = base / "spec.txt"
        self.spectrum.write_text("".join(f"{540 - i * 0.5}\t{100 + i}\n" for i in range(20)))
        self.secret = base / "secret.pem"
        self.secret.write_text("".join(f"{i}\t{i * 2}\n" for i in range(20)))  # parses as numbers, wrong extension

    def tearDown(self):
        self.tmp.cleanup()

    def test_disabled_by_default_and_health_reports_it(self):
        srv = self._serve(XPSLabHandler)
        try:
            port = srv.server_address[1]
            status, data = self._post(port, {"path": str(self.spectrum)})
            self.assertEqual(status, 403)
            self.assertIn("disabled", data["error"])
            # no information leak about whether a file exists
            status, data = self._post(port, {"path": "/etc/definitely-missing.txt"})
            self.assertEqual(status, 403)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", "/api/health")
            health = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertIs(health["local_paths"], False)
            self.assertIsNone(health["initial_file"])
            # uploads still work on a public host
            import base64
            status, data = self._post(port, {"filename": "spec.txt", "data_b64": base64.b64encode(self.spectrum.read_bytes()).decode()})
            self.assertEqual(status, 200)
            self.assertGreaterEqual(len(data["blocks"]), 1)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_loopback_server_allows_only_xps_files_and_loopback_host(self):
        class LocalHandler(XPSLabHandler):
            allow_local_paths = True

        srv = self._serve(LocalHandler)
        try:
            port = srv.server_address[1]
            status, data = self._post(port, {"path": str(self.spectrum)})
            self.assertEqual(status, 200)
            self.assertGreaterEqual(len(data["blocks"]), 1)
            # wrong extension (even if it would parse) and files outside the XPS formats are refused
            status, data = self._post(port, {"path": str(self.secret)})
            self.assertEqual(status, 403)
            self.assertIn("XPS data files", data["error"])
            status, _ = self._post(port, {"path": "/etc/passwd"})
            self.assertEqual(status, 403)
            # missing XPS file -> normal 400
            status, data = self._post(port, {"path": str(self.spectrum.with_name("nope.txt"))})
            self.assertEqual(status, 400)
            self.assertIn("File not found", data["error"])
            # DNS-rebinding style request: a foreign Host header is refused
            status, data = self._post(port, {"path": str(self.spectrum)}, host="evil.example.com:8740")
            self.assertEqual(status, 403)
            self.assertIn("localhost", data["error"])
            status, _ = self._post(port, {"path": str(self.spectrum)}, host=f"localhost:{port}")
            self.assertEqual(status, 200)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_initial_file_is_allowed_regardless_of_extension(self):
        noext = Path(self.tmp.name) / "run001"
        noext.write_text(self.spectrum.read_text())

        class LocalHandler(XPSLabHandler):
            allow_local_paths = True
            initial_file = str(noext.resolve())

        srv = self._serve(LocalHandler)
        try:
            port = srv.server_address[1]
            status, _ = self._post(port, {"path": str(noext)})
            self.assertEqual(status, 200)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_mo_demo_has_no_machine_specific_path(self):
        src = (ROOT / "xpslab.py").read_text()
        self.assertNotIn("/home/", src)
        demo = __import__("xpslab")._generate_demo("mo_oxide")
        self.assertEqual(demo["blocks"][0]["element"], "Mo")


if __name__ == "__main__":
    unittest.main(verbosity=2)
