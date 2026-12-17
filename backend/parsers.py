"""Multi-format XPS parsers and VAMAS exporter (.vms, .vgd, .vgp, .avg, .spe, .txt, .xy, .csv, .kal, .pxt)."""

import io
import json
import re
import struct
import zipfile
from pathlib import Path
import numpy as np
try:
    import olefile
except ImportError:
    olefile = None


DEFAULT_HV = 1486.6  # Al K-alpha monochromated (eV)


def _to_float(val, default=0.0):
    try:
        v = float(val)
        return v if np.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _to_int(val, default=0):
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _normalize_block(
    name,
    x_vals,
    y_vals,
    x_type="BE",
    hv=DEFAULT_HV,
    element="",
    transition="",
    pass_energy=None,
    dwell_time=None,
    sweeps=1,
    scan_mode="FAT",
    source_format="unknown",
    regions=None,
    components=None,
    metadata=None,
):
    x_arr = np.asarray(x_vals, dtype=float)
    y_arr = np.asarray(y_vals, dtype=float)
    mask = np.isfinite(x_arr) & np.isfinite(y_arr)
    x_arr = x_arr[mask]
    y_arr = y_arr[mask]
    if x_arr.size < 2:
        raise ValueError(f"Block '{name}' has fewer than 2 finite points")

    hv_val = float(hv) if hv and 100.0 <= float(hv) <= 20000.0 else DEFAULT_HV
    if str(x_type).upper().startswith("KE") or "kinetic" in str(x_type).lower():
        x_ke = x_arr
        x_be = hv_val - x_ke
    else:
        x_be = x_arr
        x_ke = hv_val - x_be

    # Sort descending in BE (standard XPS convention) if strictly monotonic or mixed
    order = np.argsort(-x_be)
    x_be = x_be[order]
    x_ke = x_ke[order]
    y_arr = y_arr[order]

    # Infer element/transition from name if omitted
    if not element:
        m = re.search(r"\b([A-Z][a-z]?)\s*(1s|2s|2p\d?/?\d?|3s|3p\d?/?\d?|3d\d?/?\d?|4s|4p|4d|4f\d?/?\d?|KLL|LMM|MNN|MVV)\b", name)
        if m:
            element = m.group(1)
            transition = transition or m.group(2)

    return {
        "name": name or "Spectrum",
        "element": element,
        "transition": transition,
        "hv": hv_val,
        "pass_energy": pass_energy,
        "dwell_time": dwell_time,
        "sweeps": sweeps,
        "scan_mode": scan_mode,
        "source_format": source_format,
        "x_be": x_be.tolist(),
        "x_ke": x_ke.tolist(),
        "y": y_arr.tolist(),
        "regions": regions or [],
        "components": components or [],
        "metadata": metadata or {},
    }


# ---------- 1. VAMAS (.vms) ISO-14976 Parser & Exporter ----------

def _parse_casa_comment_lines(comment_lines, hv):
    """Extract CASA region and CASA comp lines from VAMAS block comments."""
    regions = []
    components = []
    paren_token = re.compile(r"\(\*(.*?)\*\)")

    for line in comment_lines:
        s = line.strip()
        if s.startswith("CASA region "):
            tags = paren_token.findall(s)
            rest = paren_token.sub(" __TAG__ ", s[len("CASA region "):]).split()
            # Format: (*Name*) (*Bg*) start_ke end_ke rsf ...
            nums = []
            for tok in rest:
                if tok != "__TAG__":
                    try:
                        nums.append(float(tok))
                    except ValueError:
                        pass
            if len(nums) >= 2:
                # VAMAS Casa regions store start/end in KE
                e1 = hv - nums[0] if nums[0] < hv else nums[0]
                e2 = hv - nums[1] if nums[1] < hv else nums[1]
                regions.append({
                    "name": tags[0] if len(tags) > 0 else "Region",
                    "bg_type": tags[1] if len(tags) > 1 else "Shirley",
                    "e_start": max(e1, e2),
                    "e_end": min(e1, e2),
                    "rsf": nums[2] if len(nums) > 2 else 1.0,
                    "tag": tags[2] if len(tags) > 2 else "",
                })
        elif s.startswith("CASA comp "):
            tags = paren_token.findall(s)
            # Extract Area, MFWHM, Position numbers
            m_area = re.search(r"\bArea\s+([0-9eE.+_-]+)", s)
            m_fw = re.search(r"\bMFWHM\s+([0-9eE.+_-]+)", s)
            m_pos = re.search(r"\bPosition\s+([0-9eE.+_-]+)", s)
            m_rsf = re.search(r"\bRSF\s+([0-9eE.+_-]+)", s)
            if m_area and m_fw and m_pos:
                pos_raw = float(m_pos.group(1))
                pos_be = hv - pos_raw if pos_raw < hv else pos_raw
                components.append({
                    "name": tags[0] if len(tags) > 0 else "Comp",
                    "lineshape": (tags[1].lstrip("%&$") if len(tags) > 1 else "GL(30)") or "GL(30)",
                    "area": float(m_area.group(1)),
                    "fwhm": float(m_fw.group(1)),
                    "pos": pos_be,
                    "rsf": float(m_rsf.group(1)) if m_rsf else 1.0,
                })
    return regions, components


def parse_vamas(raw_bytes, filename="spectrum.vms"):
    text = raw_bytes.decode("latin1")
    lines = [ln.rstrip("\r\n") for ln in text.splitlines()]
    if not lines or "VAMAS" not in lines[0].upper():
        raise ValueError("Not a valid VAMAS (.vms) file")

    pos = 0

    def nxt():
        nonlocal pos
        if pos >= len(lines):
            raise ValueError("Unexpected end of VAMAS file")
        v = lines[pos]
        pos += 1
        return v

    format_id = nxt()
    institution = nxt()
    instrument = nxt()
    operator = nxt()
    experiment_id = nxt()
    n_comments = _to_int(nxt())
    global_comments = [nxt() for _ in range(max(0, n_comments))]
    exp_mode = nxt().strip().upper()
    scan_mode = nxt().strip().upper()

    is_map = exp_mode in ("MAP", "MAPDP", "MAPSV", "MAPSVDP", "SEM")
    if is_map:
        _num_spec_regions = _to_int(nxt())
        _num_pos = _to_int(nxt())
        _x_samples = _to_int(nxt())
        _y_samples = _to_int(nxt())
    elif exp_mode in ("NORM", "NORMDP"):
        # ISO-14976 NORM includes num_spectral_regions before n_exp_vars; guard against omitted variant
        if pos + 2 < len(lines):
            try:
                int(lines[pos].strip())
                int(lines[pos + 1].strip())
                float_or_str = lines[pos + 2].strip()
                # If lines[pos+1] is n_exp_vars >= 1 then lines[pos+2] is a label (not 4 trailing ints)
                # or if n_exp_vars == 0 then lines[pos+2..pos+6] are all integers.
                if _to_int(lines[pos + 1], -1) > 0:
                    try:
                        int(float_or_str)
                    except ValueError:
                        _num_spec_regions = _to_int(nxt())
                else:
                    # Wait for n_exp_vars == 0: check if there are 6 consecutive ints before non-int
                    _num_spec_regions = _to_int(nxt())
            except ValueError:
                pass

    n_exp_vars = _to_int(nxt())
    for _ in range(max(0, n_exp_vars)):
        nxt()
        nxt()

    for _ in range(4):
        cnt = _to_int(nxt())
        if cnt > 0:
            for _ in range(cnt):
                nxt()

    n_blocks = _to_int(nxt())
    blocks = []

    for b_idx in range(n_blocks):
        block_id = nxt().strip()
        sample_id = nxt().strip()
        # Date/time (7 lines)
        dt_parts = [nxt() for _ in range(7)]
        b_n_comments = _to_int(nxt())
        b_comments = [nxt() for _ in range(max(0, b_n_comments))]
        technique = nxt().strip()

        if is_map:
            nxt()
            nxt()

        for _ in range(max(0, n_exp_vars)):
            nxt()

        source_label = nxt().strip()
        hv = _to_float(nxt(), DEFAULT_HV)
        if hv <= 0 or hv > 1e6:
            hv = DEFAULT_HV
        nxt()  # strength
        nxt()  # width x
        nxt()  # width y

        if is_map:
            nxt()  # field of view x
            nxt()  # field of view y

        t_up = technique.upper()
        if t_up in ("AES DIFF", "AES DIR", "EDX", "ELS", "SNMS ENERGY SPEC", "UPS", "XPS"):
            nxt()  # incidence polar
            nxt()  # incidence azimuth
        elif t_up in ("FABMS", "FABMS ENERGY SPEC", "ISS", "SIMS", "SIMS ENERGY SPEC", "SNMS NEUTRAL", "SNMS ION"):
            for _ in range(5):
                nxt()

        analyzer_mode = nxt().strip()
        pass_energy = _to_float(nxt(), None)
        if pass_energy and pass_energy > 1e10:
            pass_energy = None
        for _ in range(7):
            nxt()

        species = nxt().strip()
        transition = nxt().strip()
        nxt()  # charged particle

        if scan_mode == "REGULAR":
            ab_label = nxt().strip()
            ab_units = nxt().strip()
            ab_start = _to_float(nxt(), 0.0)
            ab_inc = _to_float(nxt(), 0.1)
            n_ord = max(1, _to_int(nxt(), 1))
            ord_labels = []
            for _ in range(n_ord):
                ord_labels.append((nxt().strip(), nxt().strip()))
            n_vars = n_ord
        else:
            n_vars = max(2, _to_int(nxt(), 2))
            ab_label = nxt().strip()
            ab_units = nxt().strip()
            ord_labels = [(nxt().strip(), nxt().strip()) for _ in range(n_vars - 1)]
            n_ord = n_vars - 1
            ab_start, ab_inc = 0.0, 0.1

        signal_mode = nxt().strip()
        dwell = _to_float(nxt(), None)
        if dwell and dwell > 1e10:
            dwell = None
        sweeps = max(1, _to_int(nxt(), 1))
        nxt()  # signal time correction
        for _ in range(3):
            nxt()  # sample normal tilt polar, azimuth, rotation

        n_add = _to_int(nxt())
        for _ in range(max(0, n_add)):
            nxt()
            nxt()
            nxt()

        n_values = _to_int(nxt())
        n_minmax = n_ord if scan_mode == "REGULAR" else n_vars
        for _ in range(n_minmax):
            nxt()  # min
            nxt()  # max

        raw_nums = []
        while len(raw_nums) < n_values and pos < len(lines):
            for tok in lines[pos].split():
                raw_nums.append(_to_float(tok, 0.0))
            pos += 1

        if scan_mode == "REGULAR":
            n_pts = n_values // n_ord
            x_vals = ab_start + ab_inc * np.arange(n_pts, dtype=float)
            y_vals = np.array(raw_nums[: n_pts * n_ord], dtype=float).reshape(n_pts, n_ord)[:, 0]
        else:
            n_pts = n_values // n_vars
            mat = np.array(raw_nums[: n_pts * n_vars], dtype=float).reshape(n_pts, n_vars)
            x_vals = mat[:, 0]
            y_vals = mat[:, 1]

        regions, components = _parse_casa_comment_lines(b_comments, hv)
        disp_name = block_id or f"{species} {transition}".strip() or f"Block {b_idx + 1}"
        if species and transition and species.lower() not in disp_name.lower():
            disp_name = f"{species} {transition} ({disp_name})"

        blocks.append(
            _normalize_block(
                name=disp_name,
                x_vals=x_vals,
                y_vals=y_vals,
                x_type=ab_label,
                hv=hv,
                element=species,
                transition=transition,
                pass_energy=pass_energy,
                dwell_time=dwell,
                sweeps=sweeps,
                scan_mode=analyzer_mode,
                source_format="vamas",
                regions=regions,
                components=components,
                metadata={
                    "institution": institution,
                    "instrument": instrument,
                    "sample": sample_id,
                    "source_label": source_label,
                    "technique": technique,
                    "abscissa_label": ab_label,
                    "abscissa_units": ab_units,
                    "signal_mode": signal_mode,
                    "date": "-".join(dt_parts[:3]),
                },
            )
        )

    return {"format": "vamas", "blocks": blocks}


def export_vamas(blocks):
    """Export XPS Plot blocks as a valid ISO-14976 VAMAS (.vms) text file (compatible with CasaXPS)."""
    if not blocks:
        raise ValueError("No spectrum blocks to export")

    out = [
        "VAMAS Surface Chemical Analysis Standard Data Transfer Format 1988 May 4",
        "XPS Plot",
        "XPS Plot Workstation",
        "User",
        "XPS Plot Export",
        "1",
        "Casa Info Follows XPS Plot Export",
        "NORM",
        "IRREGULAR",
        str(len(blocks)),
        "1",
        "Exp Variable",
        "d",
        "0",
        "0",
        "0",
        "0",
        str(len(blocks)),
    ]

    for b in blocks:
        hv = float(b.get("hv") or DEFAULT_HV)
        x_ke = np.asarray(b["x_ke"], dtype=float)
        y = np.asarray(b["y"], dtype=float)
        # Write ascending KE (CasaXPS IRREGULAR/REGULAR preference)
        order = np.argsort(x_ke)
        x_ke = x_ke[order]
        y = y[order]

        regions_list = b.get("regions") or []
        comps_list = b.get("components") or []
        comments = [
            "Casa Info Follows",
            "0",
            "0",
            str(len(regions_list)),
        ]
        for r in regions_list:
            k1 = hv - float(r["e_start"])
            k2 = hv - float(r["e_end"])
            comments.append(
                f"CASA region (*{r.get('name', 'Region')}*) (*{r.get('bg_type', 'Shirley')}*) "
                f"{min(k1, k2):.6g} {max(k1, k2):.6g} {r.get('rsf', 1.0):.6g} 1 0 0 299 542 275 9.3 "
                f"(*{r.get('name', 'Region')}*) 0"
            )
        comments.append(str(len(comps_list)))
        for idx_c, c in enumerate(comps_list):
            pos_ke = hv - float(c["pos"])
            comments.append(
                f"CASA comp (*{c.get('name', 'Comp')}*) (*{c.get('lineshape', 'GL(30)')}*) "
                f"Area {float(c['area']):.6g} 0 1e+009 -1 1 "
                f"MFWHM {float(c['fwhm']):.6g} 0.1 10 -1 1 "
                f"Position {pos_ke:.6g} 0 3000 -1 1 "
                f"RSF {float(c.get('rsf', 1.0)):.6g} MASS 0 INDEX {idx_c} (*NoTag*) CONST (**)"
            )

        out.extend([
            b.get("name", "Spectrum"),
            b.get("metadata", {}).get("sample", "Sample"),
            "2026", "12", "17", "0", "0", "0", "0",
            str(len(comments)),
            *comments,
            "XPS",
            "0",
            b.get("metadata", {}).get("source_label", "Al (Mono)"),
            f"{hv:.8g}",
            "1e+037", "1e+037", "1e+037",
            "1e+037", "1e+037",
            b.get("scan_mode", "FAT"),
            str(b.get("pass_energy") or "20"),
            "1e+037", "1e+037", "1e+037", "1e+037", "1e+037", "1e+037", "1e+037",
            b.get("element") or "Unk",
            b.get("transition") or "1s",
            "-1",
            "2",
            "Kinetic Energy",
            "eV",
            "Intensity",
            "d",
            "pulse counting",
            str(b.get("dwell_time") or "0.1"),
            str(b.get("sweeps") or 1),
            "0",
            "1e+037", "1e+037", "1e+037",
            "0",
            str(x_ke.size * 2),
            f"{float(np.min(x_ke)):.6g}",
            f"{float(np.max(x_ke)):.6g}",
            f"{float(np.min(y)):.6g}",
            f"{float(np.max(y)):.6g}",
        ])
        for xv, yv in zip(x_ke, y):
            out.append(f"{xv:.8g}")
            out.append(f"{yv:.8g}")

    out.append("end of experiment")
    return ("\r\n".join(out) + "\r\n").encode("latin1")


# ---------- 2. Thermo Scientific / VG Avantage (.vgd / .vgp) OLE2 Parser ----------

def _extract_strings_from_bytes(buf):
    """Extract UTF-16LE and ASCII text tokens from binary OLE streams."""
    utf16 = [m.group(0).decode("utf-16le", "ignore") for m in re.finditer(rb"(?:[\x20-\x7e]\x00){3,}", buf)]
    ascii_s = [m.group(0).decode("ascii", "ignore") for m in re.finditer(rb"[\x20-\x7e]{4,}", buf)]
    return utf16 + ascii_s


def _parse_vgd_metadata(tokens):
    """Infer Thermo Avantage acquisition metadata (hv, start, step, count, pass energy, name) from OLE tokens."""
    text = "\n".join(tokens)
    hv = DEFAULT_HV
    m_hv = re.search(r"(?:ExcitationEnergy|SourceEnergy|PhotonEnergy|hv)\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)", text, re.I)
    if m_hv:
        hv = float(m_hv.group(1))
    elif "mg" in text.lower() and "1253" in text:
        hv = 1253.6

    pe = None
    m_pe = re.search(r"(?:PassEnergy|AnalyserPassEnergy)\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)", text, re.I)
    if m_pe:
        pe = float(m_pe.group(1))

    sweeps = 1
    m_sw = re.search(r"(?:NumScans|Scans|Sweeps)\s*[=:]\s*([0-9]+)", text, re.I)
    if m_sw:
        sweeps = max(1, int(m_sw.group(1)))

    x_start = None
    x_step = None
    x_count = None
    for pat, key in (
        (r"(?:XStart|StartEnergy|InitialEnergy)\s*[=:]\s*(-?[0-9]+(?:\.[0-9]+)?)", "start"),
        (r"(?:XStep|StepSize|EnergyStep|Step)\s*[=:]\s*(-?[0-9]+(?:\.[0-9]+)?)", "step"),
        (r"(?:NumPoints|DataPoints|XCount|NumChannels)\s*[=:]\s*([0-9]+)", "count"),
    ):
        m = re.search(pat, text, re.I)
        if m:
            if key == "start":
                x_start = float(m.group(1))
            elif key == "step":
                x_step = float(m.group(1))
            elif key == "count":
                x_count = int(m.group(1))

    is_ke = bool(re.search(r"Kinetic\s*Energy|EnergyType\s*[=:]\s*KE", text, re.I))
    name = ""
    m_name = re.search(r"(?:RegionName|SpectrumName|Element|Name)\s*[=:]\s*([^\r\n;]+)", text, re.I)
    if m_name:
        name = m_name.group(1).strip()

    return {
        "hv": hv,
        "pass_energy": pe,
        "sweeps": sweeps,
        "x_start": x_start,
        "x_step": x_step,
        "x_count": x_count,
        "x_type": "KE" if is_ke else "BE",
        "name": name,
    }


def _decode_ole_numeric_stream(buf, count_hint=None):
    """Attempt clean decoding of little-endian float64, float32, or int32 spectral arrays."""
    candidates = []
    # Check full-buffer or offset header + payload alignments
    offsets = [0, 4, 8, 12, 16, 20, 24, 32, 64]
    for dtype, itemsize in (("<f8", 8), ("<f4", 4), ("<i4", 4)):
        for off in offsets:
            rem = len(buf) - off
            if rem < itemsize * 8:
                continue
            if count_hint and rem == count_hint * itemsize:
                arr = np.frombuffer(buf, dtype=dtype, count=count_hint, offset=off).astype(float)
                if np.all(np.isfinite(arr)):
                    return arr, f"{dtype}@+{off}"
            if off == 0 and rem % itemsize == 0:
                arr = np.frombuffer(buf, dtype=dtype, offset=0).astype(float)
                # Plausible XPS intensity check (finite, not absurd float exponents)
                if np.all(np.isfinite(arr)) and np.max(np.abs(arr)) < 1e12 and np.ptp(arr) > 0:
                    candidates.append((arr, f"{dtype}@+0"))
        # If first 4 bytes store count:
        if len(buf) >= 4 + itemsize * 8:
            n_hdr = struct.unpack_from("<I", buf, 0)[0]
            if 8 <= n_hdr <= 100000 and len(buf) - 4 == n_hdr * itemsize:
                arr = np.frombuffer(buf, dtype=dtype, count=n_hdr, offset=4).astype(float)
                if np.all(np.isfinite(arr)):
                    return arr, f"{dtype}@+4(hdr_count)"
    return candidates[0] if candidates else (None, None)


def _parse_oleps_properties(buf):
    """Parse Microsoft OLE PropertySet ([MS-OLEPS]) named/standard properties cleanly."""
    props = {}
    if len(buf) < 48:
        return props
    try:
        n_sec = struct.unpack_from("<I", buf, 24)[0]
        if n_sec < 1:
            return props
        sec_off = struct.unpack_from("<I", buf, 44)[0]
        if sec_off + 8 > len(buf):
            return props
        _sec_size, n_props = struct.unpack_from("<II", buf, sec_off)
        if n_props > 500 or sec_off + 8 + n_props * 8 > len(buf):
            return props

        entries = {}
        for i in range(n_props):
            pid, po = struct.unpack_from("<II", buf, sec_off + 8 + i * 8)
            off = sec_off + po
            if 0 <= off < len(buf):
                entries[pid] = off

        # Codepage (PID 1): 1200 = UTF-16LE
        cp = 1200
        if 1 in entries and entries[1] + 6 <= len(buf):
            cp = struct.unpack_from("<H", buf, entries[1] + 4)[0]

        # Dictionary (PID 0) maps numeric PIDs -> Thermo property names
        names = {2: "Title", 3: "Subject", 4: "Author"}
        if 0 in entries and entries[0] + 4 <= len(buf):
            d_off = entries[0]
            cnt = struct.unpack_from("<I", buf, d_off)[0]
            pos = d_off + 4
            for _ in range(min(cnt, 300)):
                if pos + 8 > len(buf):
                    break
                pid, slen = struct.unpack_from("<II", buf, pos)
                pos += 8
                byte_len = slen * 2 if cp == 1200 else slen
                if pos + byte_len > len(buf):
                    break
                raw_s = buf[pos : pos + byte_len]
                dec = "utf-16le" if cp == 1200 else "latin1"
                names[pid] = raw_s.decode(dec, "ignore").rstrip("\x00")
                pos += byte_len
                if cp == 1200 and (byte_len % 4):
                    pos += 4 - (byte_len % 4)

        for pid, off in entries.items():
            if pid in (0, 1) or off + 6 > len(buf):
                continue
            vt = struct.unpack_from("<H", buf, off)[0]
            val = None
            if vt == 2 and off + 6 <= len(buf):
                val = struct.unpack_from("<h", buf, off + 4)[0]
            elif vt == 3 and off + 8 <= len(buf):
                val = struct.unpack_from("<i", buf, off + 4)[0]
            elif vt == 4 and off + 8 <= len(buf):
                val = float(f"{struct.unpack_from('<f', buf, off + 4)[0]:.6g}")
            elif vt == 5 and off + 12 <= len(buf):
                val = float(struct.unpack_from("<d", buf, off + 4)[0])
            elif vt == 11 and off + 6 <= len(buf):
                val = bool(struct.unpack_from("<H", buf, off + 4)[0])
            elif vt in (8, 30, 31) and off + 8 <= len(buf):
                nch = struct.unpack_from("<I", buf, off + 4)[0]
                if vt == 31 and off + 8 + nch * 2 <= len(buf):
                    val = buf[off + 8 : off + 8 + nch * 2].decode("utf-16le", "ignore").rstrip("\x00")
                elif vt in (8, 30) and off + 8 + nch <= len(buf):
                    raw_str = buf[off + 8 : off + 8 + nch]
                    dec = "utf-16le" if (b"\x00" in raw_str and len(raw_str) % 2 == 0) else "latin1"
                    val = raw_str.decode(dec, "ignore").rstrip("\x00")
            if val is not None and pid in names:
                props[names[pid]] = val
    except Exception:
        pass
    return props


def _parse_vg_space_axes(buf):
    """Extract (x_start_ke, x_step_ke) from Thermo Avantage VGSpaceAxes binary stream."""
    if len(buf) < 16:
        return None, None
    # Preferred layout in Avantage VGD/VGP (51 bytes: <dd at offset 30..46)
    candidates = [len(buf) - 21, 30] if len(buf) >= 46 else []
    candidates.extend(range(0, len(buf) - 15))
    seen = set()
    for off in candidates:
        if off < 0 or off + 16 > len(buf) or off in seen:
            continue
        seen.add(off)
        x0, dx = struct.unpack_from("<dd", buf, off)
        if np.isfinite(x0) and np.isfinite(dx) and 1.0 <= x0 <= 5000.0 and 0.001 <= abs(dx) <= 10.0:
            # Avoid denormalized sub-bit matches by ensuring clean decimal step precision
            if abs(round(dx, 6) - dx) < 1e-7:
                return float(x0), float(dx)
    return None, None


def parse_vgd_vgp(raw_bytes, filename="spectrum.vgd", selected_stream=None):
    if olefile is None:
        raise ValueError("olefile support is unavailable in this environment for .vgd/.vgp files")
    if not olefile.isOleFile(io.BytesIO(raw_bytes)):
        raise ValueError(f"'{filename}' is not a valid OLE2 Compound Document (.vgd/.vgp)")

    ole = olefile.OleFileIO(io.BytesIO(raw_bytes))
    try:
        entries = ole.listdir()
        ole_streams = []
        stream_data = {}
        all_tokens = []
        global_props = {}

        for entry in entries:
            path_str = "/".join(entry)
            data = ole.openstream(entry).read()
            stream_data[path_str] = data
            ole_streams.append({"path": path_str, "bytes": len(data)})
            if entry[-1].startswith("\x05"):
                global_props.update(_parse_oleps_properties(data))
            else:
                all_tokens.extend(_extract_strings_from_bytes(data))

        meta = _parse_vgd_metadata(all_tokens)
        if global_props.get("SourceEnergy"):
            meta["hv"] = float(global_props["SourceEnergy"])
        if global_props.get("PassEnergy"):
            meta["pass_energy"] = float(global_props["PassEnergy"])
        if global_props.get("Scans"):
            meta["sweeps"] = max(1, int(global_props["Scans"]))
        if global_props.get("DwellTime"):
            meta["dwell_time"] = float(global_props["DwellTime"])
        if not meta["name"] and global_props.get("Title"):
            meta["name"] = str(global_props["Title"]).strip()

        # Group streams by parent folder (supports multi-region .vgp project trees!)
        groups = {}
        for path_str, data in stream_data.items():
            parts = path_str.split("/")
            parent = "/".join(parts[:-1]) if len(parts) > 1 else ""
            groups.setdefault(parent, {})[parts[-1]] = data

        skip_names = {
            "vgdataaxes", "vgspaceaxes", "vgdatabackmarker", "vgoverlaymarkers",
            "versioninfo", "numberofentries", "parameters",
        }

        blocks = []
        if selected_stream and selected_stream in stream_data:
            arr, enc = _decode_ole_numeric_stream(stream_data[selected_stream], meta["x_count"])
            if arr is None:
                raise ValueError(f"Stream '{selected_stream}' could not be decoded as numeric spectral data")
            x_vals = _build_x_from_meta(meta, arr.size)
            blocks.append(
                _normalize_block(
                    name=f"{Path(filename).stem} [{selected_stream}]",
                    x_vals=x_vals,
                    y_vals=arr,
                    x_type=meta["x_type"],
                    hv=meta["hv"],
                    pass_energy=meta["pass_energy"],
                    dwell_time=meta.get("dwell_time"),
                    sweeps=meta["sweeps"],
                    source_format=Path(filename).suffix.lstrip(".").lower() or "vgd",
                    metadata={"stream": selected_stream, "encoding": enc, "ole_streams": ole_streams},
                )
            )
        else:
            for parent, leaf_map in groups.items():
                # Skip Windows OLE metadata/audit folders
                if parent.lower().startswith("audittrail"):
                    continue

                # Extract per-folder OLEPS properties if present
                gprops = dict(global_props)
                for k, buf in leaf_map.items():
                    if k.startswith("\x05"):
                        gprops.update(_parse_oleps_properties(buf))

                # Priority match for Thermo Avantage & synthetic Y streams
                y_key = None
                x_key = None
                by_lower = {k.lower(): k for k in leaf_map}
                for cand in ("vgdata", "ydata", "y_data", "spectrum", "spectra", "data", "intensity", "counts"):
                    if cand in by_lower:
                        y_key = by_lower[cand]
                        break
                for cand in ("xdata", "x_data", "xaxis", "energy"):
                    if cand in by_lower:
                        x_key = by_lower[cand]
                        break

                if y_key is None:
                    # Fallback: try non-metadata numeric streams only (ignore \x05* PropertySets & axes headers)
                    for k, buf in leaf_map.items():
                        kl = k.lower()
                        if k.startswith("\x05") or kl in skip_names or "audit" in kl or "marker" in kl:
                            continue
                        arr, _ = _decode_ole_numeric_stream(buf, meta["x_count"])
                        if arr is not None and arr.size >= 16:
                            y_key = k
                            break

                if y_key is None:
                    continue

                grp_tokens = []
                for k, buf in leaf_map.items():
                    if not k.startswith("\x05"):
                        grp_tokens.extend(_extract_strings_from_bytes(buf))
                gmeta = _parse_vgd_metadata(grp_tokens) if grp_tokens else dict(meta)
                if gmeta["x_start"] is None:
                    gmeta = dict(meta)
                if gprops.get("SourceEnergy"):
                    gmeta["hv"] = float(gprops["SourceEnergy"])
                if gprops.get("PassEnergy"):
                    gmeta["pass_energy"] = float(gprops["PassEnergy"])
                if gprops.get("Scans"):
                    gmeta["sweeps"] = max(1, int(gprops["Scans"]))
                if gprops.get("DwellTime"):
                    gmeta["dwell_time"] = float(gprops["DwellTime"])

                # Decode count hint from VGDataAxes if present (Avantage stores interval count = n_pts - 1)
                count_hint = gmeta["x_count"]
                if "vgdataaxes" in by_lower and len(leaf_map[by_lower["vgdataaxes"]]) >= 16:
                    n_iv = struct.unpack_from("<I", leaf_map[by_lower["vgdataaxes"]], 12)[0]
                    if 4 <= n_iv <= 200000 and len(leaf_map[y_key]) == (n_iv + 1) * 8:
                        count_hint = n_iv + 1
                    elif 4 <= n_iv <= 200000 and len(leaf_map[y_key]) == n_iv * 8:
                        count_hint = n_iv

                y_arr, enc = _decode_ole_numeric_stream(leaf_map[y_key], count_hint)
                if y_arr is None or y_arr.size < 4:
                    continue

                if x_key:
                    x_arr, _ = _decode_ole_numeric_stream(leaf_map[x_key], y_arr.size)
                    if x_arr is None or x_arr.size != y_arr.size:
                        x_arr = _build_x_from_meta(gmeta, y_arr.size)
                elif "vgspaceaxes" in by_lower:
                    x0_ke, dx_ke = _parse_vg_space_axes(leaf_map[by_lower["vgspaceaxes"]])
                    if x0_ke is not None and dx_ke is not None:
                        x_arr = x0_ke + dx_ke * np.arange(y_arr.size, dtype=float)
                        gmeta["x_type"] = "KE"
                    else:
                        x_arr = _build_x_from_meta(gmeta, y_arr.size)
                else:
                    x_arr = _build_x_from_meta(gmeta, y_arr.size)

                bname = gprops.get("Title") or gmeta["name"] or parent or Path(filename).stem
                if parent and parent != "/" and bname == gprops.get("Title"):
                    bname = f"{parent}"
                sample_name = gprops.get("Parent Experiment Object Name") or Path(filename).stem
                blocks.append(
                    _normalize_block(
                        name=str(bname).strip(),
                        x_vals=x_arr,
                        y_vals=y_arr,
                        x_type=gmeta["x_type"],
                        hv=gmeta["hv"],
                        pass_energy=gmeta["pass_energy"],
                        dwell_time=gmeta.get("dwell_time"),
                        sweeps=gmeta["sweeps"],
                        source_format=Path(filename).suffix.lstrip(".").lower() or "vgd",
                        metadata={
                            "ole_group": parent or "/",
                            "y_stream": y_key,
                            "encoding": enc,
                            "sample": str(sample_name),
                            "instrument": str(gprops.get("Instrument") or ""),
                        },
                    )
                )

        if not blocks:
            stream_names = ", ".join(s["path"] for s in ole_streams[:12])
            raise ValueError(
                f"No numeric spectrum stream automatically matched in '{filename}'. "
                f"Found OLE streams: [{stream_names}]"
            )

        return {"format": "vgd/vgp", "blocks": blocks, "ole_streams": ole_streams}
    finally:
        ole.close()


def _build_x_from_meta(meta, n_pts):
    if meta["x_start"] is not None and meta["x_step"] is not None:
        return meta["x_start"] + meta["x_step"] * np.arange(n_pts, dtype=float)
    return np.arange(n_pts, dtype=float)


# ---------- 3. VG Avantage / Eclipse ASCII (.avg) ----------

def parse_avg(raw_bytes, filename="spectrum.avg"):
    text = raw_bytes.decode("latin1")
    lines = text.splitlines()
    hv = DEFAULT_HV
    pe = None
    dwell = None
    sweeps = 1
    x_start, x_step = 0.0, 0.1
    x_type = "BE"
    region_name = Path(filename).stem
    sample_name = ""
    instrument = ""
    y_vals = []
    section = ""
    is_format4 = False

    for line in lines:
        s = line.strip()
        if not s or s.startswith(";"):
            continue

        if s.startswith("$"):
            if s.upper().startswith("$FORMAT"):
                is_format4 = "=4" in s.replace(" ", "")
                section = "HDR"
                continue
            if s.upper().startswith("$PROPERTIES"):
                section = "PROPS"
                continue
            if s.upper().startswith("$DATAAXES"):
                section = "DATAAXES"
                continue
            if s.upper().startswith("$SPACEAXES"):
                section = "SPACEAXES"
                continue
            if s.upper().startswith("$DATA"):
                section = "DATA"
                continue
            if "=" in s:
                section = "SIMPLE"
                k, v = [p.strip() for p in s[1:].split("=", 1)]
                ku = k.upper()
                v_clean = v.strip("'\" ")
                if "XSTART" in ku or ku == "STARTENERGY":
                    x_start = _to_float(v_clean, x_start)
                elif "XSTEP" in ku or "STEP" in ku:
                    x_step = _to_float(v_clean, x_step)
                elif "PASS" in ku:
                    pe = _to_float(v_clean, None)
                elif "SCAN" in ku or "SWEEP" in ku:
                    sweeps = max(1, _to_int(v_clean, 1))
                elif "SOURCE" in ku or "PHOTON" in ku or ku == "ENERGY":
                    val = _to_float(v_clean, None)
                    if val and val > 100:
                        hv = val
                    elif "mg" in v_clean.lower():
                        hv = 1253.6
                elif "AXISLABEL" in ku or "XUNIT" in ku or "ENERGYTYPE" in ku:
                    if "ke" in v_clean.lower() or "kinetic" in v_clean.lower():
                        x_type = "KE"
                elif ku in ("TITLE", "NAME", "REGION", "SPACE"):
                    if v_clean:
                        region_name = v_clean
                continue

        if section == "PROPS" and "=" in s:
            key_part, val_part = s.split("=", 1)
            prop_key = key_part.split(":", 1)[0].strip().upper()
            v_clean = val_part.strip().strip("'")
            if prop_key == "DS_EXT_SUPROPID_TITLE" and v_clean:
                region_name = v_clean
            elif prop_key == "DS_EXT_SUPROPID_SUBJECT" and v_clean:
                sample_name = v_clean
            elif prop_key == "DS_GEPROPID_INSTRUMENT" and v_clean:
                instrument = v_clean
            elif prop_key == "DS_SOPROPID_ENERGY":
                val = _to_float(v_clean, None)
                if val and val > 100:
                    hv = float(f"{val:.6g}")
            elif prop_key == "DS_ANPROPID_PASS":
                val = _to_float(v_clean, None)
                if val is not None:
                    pe = float(f"{val:.6g}")
            elif prop_key == "DS_ACPROPID_ACQ_TIME":
                val = _to_float(v_clean, None)
                if val is not None:
                    dwell = float(f"{val:.6g}")
            elif prop_key == "DS_ACPROPID_PERIODS":
                sweeps = max(1, _to_int(v_clean, 1))
            continue

        if section == "SPACEAXES" and "=" in s:
            _, spec = s.split("=", 1)
            parts = [p.strip().strip("'") for p in spec.split(",")]
            if len(parts) >= 2:
                x_start = _to_float(parts[0], x_start)
                x_step = _to_float(parts[1], x_step)
                # Thermo Avantage $FORMAT=4 $SPACEAXES stores Kinetic Energy unless explicitly labeled Binding
                spec_low = spec.lower()
                if "binding" in spec_low:
                    x_type = "BE"
                elif is_format4 or "kinetic" in spec_low or "energy" in spec_low:
                    x_type = "KE"
            continue

        if section == "DATA":
            payload = s.split("=", 1)[1] if s.upper().startswith("LIST@") and "=" in s else s
            for tok in payload.replace(",", " ").split():
                try:
                    y_vals.append(float(tok))
                except ValueError:
                    pass

    if len(y_vals) < 2:
        raise ValueError("No spectral data points found in .avg file")

    x_vals = x_start + x_step * np.arange(len(y_vals), dtype=float)
    blk = _normalize_block(
        name=region_name,
        x_vals=x_vals,
        y_vals=y_vals,
        x_type=x_type,
        hv=hv,
        pass_energy=pe,
        dwell_time=dwell,
        sweeps=sweeps,
        source_format="avg",
        metadata={"sample": sample_name, "instrument": instrument},
    )
    return {"format": "avg", "blocks": [blk]}


# ---------- 4. PHI MultiPak (.spe) ----------

def parse_spe(raw_bytes, filename="spectrum.spe"):
    idx_start = raw_bytes.find(b"SOFH")
    idx_end = raw_bytes.find(b"EOFH")
    if idx_start == -1 or idx_end == -1 or idx_end <= idx_start:
        # Try generic ASCII fallback
        return parse_ascii_xy(raw_bytes, filename=filename, fmt="spe")

    hdr = raw_bytes[idx_start:idx_end].decode("latin1", errors="ignore")
    payload = raw_bytes[idx_end + 4:]
    # Strip leading newline/CR after EOFH
    payload = payload.lstrip(b"\r\n")

    hv = DEFAULT_HV
    m_src = re.search(r"XRaySource:\s*.*?([0-9]+\.[0-9]+)", hdr, re.I)
    if m_src:
        hv = float(m_src.group(1))

    blocks = []
    # Find SpectralRegDef lines: SpectralRegDef: idx num name pts step start end ...
    reg_defs = re.findall(r"SpectralRegDef:\s*([^\r\n]+)", hdr)
    if reg_defs and len(payload) >= 8:
        offset = 0
        for r_line in reg_defs:
            parts = r_line.split()
            if len(parts) >= 6:
                rname = parts[2]
                n_pts = _to_int(parts[3], 0)
                step = _to_float(parts[4], 0.1)
                start_e = _to_float(parts[5], 0.0)
                if n_pts >= 2 and offset + n_pts * 4 <= len(payload):
                    y_arr = np.frombuffer(payload, dtype="<f4", count=n_pts, offset=offset).astype(float)
                    offset += n_pts * 4
                    x_arr = start_e + step * np.arange(n_pts, dtype=float)
                    blocks.append(
                        _normalize_block(
                            name=rname,
                            x_vals=x_arr,
                            y_vals=y_arr,
                            x_type="BE",
                            hv=hv,
                            source_format="spe",
                        )
                    )
    if not blocks:
        # Single float32 payload fallback
        n_pts = len(payload) // 4
        if n_pts >= 4:
            y_arr = np.frombuffer(payload[: n_pts * 4], dtype="<f4").astype(float)
            if np.all(np.isfinite(y_arr)):
                blocks.append(
                    _normalize_block(
                        name=Path(filename).stem,
                        x_vals=np.arange(n_pts, dtype=float),
                        y_vals=y_arr,
                        x_type="BE",
                        hv=hv,
                        source_format="spe",
                    )
                )
    if not blocks:
        raise ValueError("Could not decode PHI .spe payload")
    return {"format": "spe", "blocks": blocks}


# ---------- 5. ASCII Spectra (.txt, .xy, .csv, .tsv, .dat, .asc, .kal, .pxt) ----------

def parse_ascii_xy(raw_bytes, filename="spectrum.txt", fmt=None):
    text = raw_bytes.decode("utf-8", errors="replace")
    lines = text.splitlines()

    hv = DEFAULT_HV
    x_type = "BE"
    pe = None
    col_names = []
    rows = []

    for line in lines:
        s = line.strip()
        if not s:
            continue
        # Detect metadata in header/comment lines
        if s.startswith("#") or s.startswith("//") or s.startswith(";") or not re.match(r"^[+-]?(\d|\.\d)", s):
            low = s.lower()
            if "kinetic" in low or re.search(r"\bke\b", low):
                x_type = "KE"
            elif "binding" in low or re.search(r"\bbe\b", low):
                x_type = "BE"
            m_hv = re.search(r"(?:hv|photon|excitation)\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)", low)
            if m_hv:
                hv = float(m_hv.group(1))
            m_pe = re.search(r"pass\s*energy\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)", low)
            if m_pe:
                pe = float(m_pe.group(1))
            # Check if header row with column names
            if not col_names and ("," in s or "\t" in s or len(s.split()) >= 2):
                cleaned = s.lstrip("#/; ").strip()
                parts = [p.strip() for p in re.split(r"[,;\t]+", cleaned)] if ("," in cleaned or ";" in cleaned or "\t" in cleaned) else cleaned.split()
                if len(parts) >= 2 and all(not _is_num(p) for p in parts[:2]):
                    col_names = parts
            continue

        # Parse numeric row
        parts = [p for p in re.split(r"[\s,;]+", s) if p]
        nums = []
        ok = True
        for tok in parts:
            try:
                nums.append(float(tok))
            except ValueError:
                ok = False
                break
        if ok and len(nums) >= 2:
            rows.append(nums)

    if len(rows) < 2:
        raise ValueError(f"Could not find at least 2 numeric (X, Y) rows in '{filename}'")

    # Keep rows with matching column width
    width = min(len(r) for r in rows)
    mat = np.array([r[:width] for r in rows], dtype=float)
    x_vals = mat[:, 0]

    # Heuristic: if X spans typical KE > 1200 for C 1s or user didn't tag KE, check label
    stem = Path(filename).stem
    ext = fmt or Path(filename).suffix.lstrip(".").lower() or "txt"
    blocks = []
    for col_idx in range(1, width):
        cname = col_names[col_idx] if col_idx < len(col_names) else (stem if width == 2 else f"{stem} col {col_idx}")
        blocks.append(
            _normalize_block(
                name=cname,
                x_vals=x_vals,
                y_vals=mat[:, col_idx],
                x_type=x_type,
                hv=hv,
                pass_energy=pe,
                source_format=ext,
            )
        )
    return {"format": ext, "blocks": blocks}


def _is_num(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


# ---------- Dispatcher ----------

def parse_xps_file(raw_bytes, filename, selected_stream=None):
    """Auto-detect and parse any supported XPS format (.vms, .vgd, .vgp, .avg, .spe, .txt, .xy, .csv, etc.)."""
    ext = Path(filename).suffix.lower()

    if ext == ".json":
        obj = json.loads(raw_bytes.decode("utf-8"))
        if isinstance(obj, dict) and "blocks" in obj:
            return {"format": "xpsplot.json", "blocks": obj["blocks"]}
        raise ValueError("JSON file is not an XPS Plot project")

    if ext == ".vms" or raw_bytes.lstrip().startswith(b"VAMAS"):
        return parse_vamas(raw_bytes, filename)

    if ext in (".vgd", ".vgp") or (olefile is not None and olefile.isOleFile(io.BytesIO(raw_bytes))):
        return parse_vgd_vgp(raw_bytes, filename, selected_stream=selected_stream)

    if ext == ".avg" or b"$DATA" in raw_bytes[:4096]:
        return parse_avg(raw_bytes, filename)

    if ext == ".spe" or raw_bytes.lstrip().startswith(b"SOFH"):
        return parse_spe(raw_bytes, filename)

    return parse_ascii_xy(raw_bytes, filename, fmt=ext.lstrip(".") or "txt")


BATCH_XPS_EXTENSIONS = {
    ".avg", ".vgd", ".vgp", ".vms", ".spe",
    ".txt", ".xy", ".csv", ".tsv", ".dat", ".asc", ".kal", ".pxt",
}


def batch_convert_to_vamas(items, combine=True):
    """
    Convert multiple XPS files (.avg, .vgd, .vgp, .spe, .xy, ...) into VAMAS (.vms),
    matching Thermo DataSpace_BatchDump -> CasaXPS workflows.

    Returns dict with:
      filename, mime, content_bytes, blocks, files_converted, errors
    """
    all_blocks = []
    per_file_vms = []
    used_stems = {}
    errors = []
    files_converted = 0

    for rel_name, raw_bytes in items:
        try:
            parsed = parse_xps_file(raw_bytes, rel_name)
        except Exception as exc:
            errors.append({"file": rel_name, "error": str(exc)})
            continue

        blocks = parsed.get("blocks") or []
        if not blocks:
            errors.append({"file": rel_name, "error": "No spectra found"})
            continue

        files_converted += 1
        stem = Path(rel_name).stem
        # Preserve source file identity in combined multi-block VAMAS when block titles repeat (e.g. "Ti2p Scan")
        for blk in blocks:
            bcopy = dict(blk)
            meta = dict(bcopy.get("metadata") or {})
            meta.setdefault("source_file", rel_name)
            bcopy["metadata"] = meta
            if stem and stem.lower() not in bcopy.get("name", "").lower() and len(items) > 1:
                bcopy["name"] = f"{bcopy['name']} ({stem})"
            all_blocks.append(bcopy)

        if not combine:
            cnt = used_stems.get(stem, 0) + 1
            used_stems[stem] = cnt
            out_name = f"{stem}.vms" if cnt == 1 else f"{stem}_{cnt}.vms"
            per_file_vms.append((out_name, export_vamas(blocks)))

    if not all_blocks:
        detail = errors[0]["error"] if errors else "No supported XPS files provided"
        raise ValueError(f"Batch conversion failed: {detail}")

    if combine:
        out_bytes = export_vamas(all_blocks)
        return {
            "filename": "batch-converted.vms",
            "mime": "text/plain; charset=latin1",
            "content_bytes": out_bytes,
            "blocks": all_blocks,
            "files_converted": files_converted,
            "errors": errors,
        }

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for out_name, vms_bytes in per_file_vms:
            zf.writestr(out_name, vms_bytes)
    return {
        "filename": "batch-converted-vms.zip",
        "mime": "application/zip",
        "content_bytes": zbuf.getvalue(),
        "blocks": all_blocks,
        "files_converted": files_converted,
        "errors": errors,
    }


def batch_convert_b64_payload(files_payload, combine=True):
    """Shared JSON API helper for batch converting base64-encoded files to .vms or .zip."""
    import base64

    items = [
        (f["filename"], base64.b64decode(f["data_b64"]))
        for f in (files_payload or [])
        if f.get("filename") and f.get("data_b64")
    ]
    res = batch_convert_to_vamas(items, combine=combine)
    return {
        "filename": res["filename"],
        "mime": res["mime"],
        "data_b64": base64.b64encode(res["content_bytes"]).decode("ascii"),
        "blocks": res["blocks"],
        "files_converted": res["files_converted"],
        "block_count": len(res["blocks"]),
        "errors": res["errors"],
    }
