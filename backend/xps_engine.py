"""Scientific XPS engine: backgrounds, lineshapes, constrained fitting, quantification, PCA."""

import re
import numpy as np
from scipy import optimize, signal, special


# ---------- Background subtraction ----------

def compute_background(x_be, y, method="Shirley", e_start=None, e_end=None, avg_width=1, params=None):
    """
    Compute XPS background over [min(e_start, e_end), max(e_start, e_end)].
    Inputs x_be and y are 1D arrays in the spectrum's native order.
    Returns (indices, x_region, bg_region) in the original spectrum ordering.
    """
    x_arr = np.asarray(x_be, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    if x_arr.size < 3:
        raise ValueError("Spectrum must contain at least 3 points")

    lo = float(np.min(x_arr)) if e_start is None or e_end is None else float(min(e_start, e_end))
    hi = float(np.max(x_arr)) if e_start is None or e_end is None else float(max(e_start, e_end))
    mask = (x_arr >= lo - 1e-9) & (x_arr <= hi + 1e-9)
    idx = np.where(mask)[0]
    if idx.size < 3:
        raise ValueError("Region must span at least 3 data points")

    xr = x_arr[idx]
    yr = y_arr[idx]

    # Sort by increasing BE internally for uniform integration
    order = np.argsort(xr)
    xs = xr[order]
    ys = yr[order]
    n = xs.size

    w = max(1, min(int(avg_width or 1), n // 3))
    y_low = float(np.mean(ys[:w]))    # low-BE end
    y_high = float(np.mean(ys[-w:]))  # high-BE end

    m = (method or "Shirley").strip().lower()
    p = params or {}

    if m in ("none", "zero"):
        bs = np.zeros_like(ys)
    elif m == "linear":
        t = (xs - xs[0]) / max(xs[-1] - xs[0], 1e-12)
        bs = y_low + (y_high - y_low) * t
    elif m in ("shirley", "iterated shirley", "smart shirley"):
        bs = _shirley(xs, ys, y_low, y_high, smart=(m == "smart shirley"))
    elif m in ("u 2 tougaard", "tougaard", "u 3 tougaard"):
        b_param = float(p.get("B", 2866.0))
        c_param = float(p.get("C", 1643.0))
        d_param = float(p.get("D", 0.0 if m != "u 3 tougaard" else 1.0))
        auto_scale = bool(p.get("auto_scale", True))
        bs = _tougaard(xs, ys, y_low, y_high, b_param, c_param, d_param, auto_scale)
    else:
        raise ValueError(f"Unsupported background method: {method}")

    # Restore region order
    inv = np.empty_like(order)
    inv[order] = np.arange(n)
    return idx, xr, bs[inv]


def _shirley(xs, ys, y_low, y_high, smart=False, max_iter=100, tol=1e-6):
    n = xs.size
    t = (xs - xs[0]) / max(xs[-1] - xs[0], 1e-12)
    bs = y_low + (y_high - y_low) * t
    scale_tol = tol * max(1.0, abs(y_high - y_low), float(np.ptp(ys)))

    for _ in range(max_iter):
        diff = ys - bs
        if smart:
            diff = np.maximum(diff, 0.0)
        # Cumulative trapezoidal integral from low-BE (xs[0]) to each xs[i]
        dx = np.diff(xs)
        seg = 0.5 * (diff[:-1] + diff[1:]) * dx
        cum = np.concatenate(([0.0], np.cumsum(seg)))
        total = cum[-1]
        if abs(total) < 1e-15:
            new_bs = y_low + (y_high - y_low) * t
        else:
            new_bs = y_low + (y_high - y_low) * (cum / total)
        if np.max(np.abs(new_bs - bs)) < scale_tol:
            bs = new_bs
            break
        bs = new_bs
    return bs


def _tougaard(xs, ys, y_low, y_high, b_param, c_param, d_param, auto_scale=True):
    """
    Tougaard universal inelastic scattering background:
      K(T) = B * T / ((C + T^2)^2 + D * T^2),  T = BE - BE' > 0
    When auto_scale=True (CasaXPS U 2 / U 3 Tougaard convention), B is scaled
    so the background meets y_high at the high-BE endpoint.
    """
    n = xs.size
    dx = np.gradient(xs)
    sig = np.maximum(ys - y_low, 0.0)

    # Lower-triangular energy-loss matrix T_ij = xs[i] - xs[j] for j <= i
    T = xs[:, None] - xs[None, :]
    mask = T > 0.0
    Tpos = np.where(mask, T, 0.0)
    denom = (c_param + Tpos * Tpos) ** 2 + d_param * (Tpos * Tpos)
    K = np.where(mask & (denom > 0), (b_param * Tpos) / denom, 0.0)

    raw_step = K @ (sig * dx)
    if auto_scale and abs(raw_step[-1]) > 1e-15:
        scale = (y_high - y_low) / raw_step[-1]
        raw_step = raw_step * scale
    return y_low + raw_step


# ---------- Lineshapes ----------

_LINESHAPE_RX = re.compile(r"^\s*([A-Za-z]+)\s*(?:\(([^)]*)\))?\s*$")


def parse_lineshape(spec):
    """Parse CasaXPS lineshape specification like 'GL(30)', 'LA(1.5,2.4,60)', 'Voigt(0.5)'."""
    s = (spec or "GL(30)").strip()
    m = _LINESHAPE_RX.match(s)
    if not m:
        raise ValueError(f"Invalid lineshape specification: {spec}")
    kind = m.group(1).upper()
    args_str = m.group(2)
    args = []
    if args_str and args_str.strip():
        for tok in args_str.split(","):
            args.append(float(tok.strip()))
    return kind, args


def _norm_gaussian(dx, fwhm):
    sigma = max(fwhm / 2.3548200450309493, 1e-9)
    return np.exp(-0.5 * (dx / sigma) ** 2) / (sigma * np.sqrt(2.0 * np.pi))


def _norm_lorentzian(dx, fwhm):
    gamma = max(fwhm * 0.5, 1e-9)
    return (gamma / np.pi) / (dx * dx + gamma * gamma)


def _normalize_on_wide_grid(fn, pos, fwhm):
    """Compute normalization factor via fine grid integral on [pos - 25*fwhm, pos + 25*fwhm]."""
    half = max(25.0 * fwhm, 5.0)
    grid = np.linspace(pos - half, pos + half, 1201)
    vals = fn(grid)
    area = float(np.trapezoid(vals, grid))
    return area if area > 1e-18 else 1.0


def evaluate_lineshape(x, pos, fwhm, spec="GL(30)"):
    """Evaluate a unit-area normalized XPS lineshape at coordinates x."""
    x_arr = np.asarray(x, dtype=float)
    fwhm = max(float(fwhm), 1e-4)
    kind, args = parse_lineshape(spec)
    dx = x_arr - pos

    if kind == "GL":
        mix = np.clip(args[0] if args else 30.0, 0.0, 100.0) / 100.0
        def raw(xv):
            d = xv - pos
            u2 = (d / fwhm) ** 2
            return np.exp(-4.0 * np.log(2.0) * (1.0 - mix) * u2) / (1.0 + 4.0 * mix * u2)
        norm = _normalize_on_wide_grid(raw, pos, fwhm)
        return raw(x_arr) / norm

    if kind == "SGL":
        mix = np.clip(args[0] if args else 30.0, 0.0, 100.0) / 100.0
        return (1.0 - mix) * _norm_gaussian(dx, fwhm) + mix * _norm_lorentzian(dx, fwhm)

    if kind == "VOIGT":
        # Parameterized by Lorentzian fraction (0..100, default 30)
        frac = np.clip(args[0] if args else 30.0, 1.0, 99.0) / 100.0
        gamma = 0.5 * fwhm * frac
        sigma = max((fwhm * (1.0 - 0.5 * frac)) / 2.3548200450309493, 1e-6)
        z = (dx + 1j * gamma) / (sigma * np.sqrt(2.0))
        return np.real(special.wofz(z)) / (sigma * np.sqrt(2.0 * np.pi))

    if kind in ("LA", "LF", "TLA"):
        # CasaXPS LA(alpha, beta, m) / LF(alpha, beta, w, m)
        alpha = max(args[0] if len(args) >= 1 else 1.5, 0.05)
        beta = max(args[1] if len(args) >= 2 else alpha, 0.05)
        if kind == "LF":
            damp_w = max(args[2] if len(args) >= 3 else 50.0, 1.0)
            gauss_m = args[3] if len(args) >= 4 else 60.0
        else:
            damp_w = 200.0 if kind == "LA" else 100.0
            gauss_m = args[2] if len(args) >= 3 else 50.0

        # Asymmetric Lorentzian evaluated on fine grid and convolved with Gaussian
        sigma_g = max(0.05 * fwhm, (gauss_m / 100.0) * (fwhm / 2.3548200450309493))
        half_w = max(18.0 * fwhm, 8.0)
        n_grid = 801
        g_x = np.linspace(-half_w, half_w, n_grid)
        step = g_x[1] - g_x[0]
        g_l = np.where(
            g_x >= 0.0,
            np.power(1.0 + 4.0 * (g_x / fwhm) ** 2, -alpha),
            np.power(1.0 + 4.0 * (g_x / fwhm) ** 2, -beta),
        )
        # Apply finite-tail damping
        g_l = g_l / (1.0 + (g_x / (damp_w * fwhm * 0.25)) ** 2)
        gauss_k = np.exp(-0.5 * (g_x / sigma_g) ** 2)
        gauss_k /= np.sum(gauss_k) * step
        conv = signal.fftconvolve(g_l, gauss_k, mode="same") * step
        area = float(np.trapezoid(conv, g_x))
        if area > 1e-18:
            conv /= area
        return np.interp(dx, g_x, conv, left=0.0, right=0.0)

    if kind == "DS":
        # Doniach-Sunjic lineshape convolved with Gaussian and softly damped far from peak
        asym = np.clip(args[0] if len(args) >= 1 else 0.15, 0.0, 0.49)
        gamma = max(0.35 * fwhm, 1e-4)
        sigma_g = max(0.3 * fwhm, 1e-4)
        half_w = max(18.0 * fwhm, 8.0)
        g_x = np.linspace(-half_w, half_w, 801)
        step = g_x[1] - g_x[0]
        ds_raw = np.cos(0.5 * np.pi * asym + (1.0 - asym) * np.arctan(g_x / gamma)) / np.power(
            gamma * gamma + g_x * g_x, 0.5 * (1.0 - asym)
        )
        ds_raw = np.maximum(ds_raw, 0.0) / (1.0 + (g_x / (12.0 * fwhm)) ** 2)
        gauss_k = np.exp(-0.5 * (g_x / sigma_g) ** 2)
        gauss_k /= np.sum(gauss_k) * step
        conv = signal.fftconvolve(ds_raw, gauss_k, mode="same") * step
        area = float(np.trapezoid(conv, g_x))
        if area > 1e-18:
            conv /= area
        return np.interp(dx, g_x, conv, left=0.0, right=0.0)

    raise ValueError(f"Unsupported lineshape '{kind}'")


# ---------- Constrained Peak Fitting ----------

def _opt_float(mapping, key, default):
    val = mapping.get(key)
    if val is None or val == "":
        return default
    v = float(val)
    return v if np.isfinite(v) else default


def _resolve_params(free_vec, comps, free_map):
    """Expand free optimization vector into full (area, pos, fwhm) arrays respecting constraints."""
    n = len(comps)
    vals = np.zeros((n, 3), dtype=float)
    # First assign independent / fixed parameters
    for i, c in enumerate(comps):
        for j, key in enumerate(("area", "pos", "fwhm")):
            idx = free_map.get((i, key))
            if idx is not None:
                vals[i, j] = free_vec[idx]
            else:
                vals[i, j] = float(c[key])

    # Apply relational constraints (multi-pass for chained refs)
    name_to_idx = {c["id"]: i for i, c in enumerate(comps)}
    for _ in range(max(2, n)):
        for i, c in enumerate(comps):
            cons = c.get("constraints") or {}
            pos_c = cons.get("pos_ref")
            if pos_c and pos_c.get("ref_id") in name_to_idx and pos_c.get("ref_id") != c["id"]:
                r = name_to_idx[pos_c["ref_id"]]
                vals[i, 1] = vals[r, 1] + _opt_float(pos_c, "offset", 0.0)

            area_c = cons.get("area_ref")
            if area_c and area_c.get("ref_id") in name_to_idx and area_c.get("ref_id") != c["id"]:
                r = name_to_idx[area_c["ref_id"]]
                vals[i, 0] = vals[r, 0] * _opt_float(area_c, "ratio", 1.0)

            fwhm_c = cons.get("fwhm_ref")
            if fwhm_c and fwhm_c.get("ref_id") in name_to_idx and fwhm_c.get("ref_id") != c["id"]:
                r = name_to_idx[fwhm_c["ref_id"]]
                vals[i, 2] = vals[r, 2] * _opt_float(fwhm_c, "ratio", 1.0)

    return vals


def fit_components(x_be, y, bg, region_indices, components, evaluate_only=False):
    """
    Fit synthetic components to y - bg over region_indices using scipy.optimize.least_squares.
    Supports fixed flags, min/max bounds, and relational constraints (area_ref, pos_ref, fwhm_ref).
    If evaluate_only=True, evaluates curves at the current component parameters without fitting.
    """
    if not components:
        raise ValueError("Add at least one component before fitting")

    xr = np.asarray(x_be, dtype=float)[region_indices]
    yr = np.asarray(y, dtype=float)[region_indices]
    bgr = np.asarray(bg, dtype=float)
    if bgr.size != xr.size:
        raise ValueError("Background length must match region length")

    y_sub = yr - bgr
    x_min, x_max = float(np.min(xr)), float(np.max(xr))
    y_span = max(float(np.max(y_sub) - np.min(y_sub)), 1.0)
    area_scale = y_span * max(x_max - x_min, 1.0)

    free_vec = []
    lb = []
    ub = []
    free_map = {}

    if not evaluate_only:
        for i, c in enumerate(components):
            cons = c.get("constraints") or {}
            # Area
            if not c.get("fix_area") and not (cons.get("area_ref") or {}).get("ref_id"):
                lo = max(0.0, _opt_float(c, "area_min", 0.0))
                hi = _opt_float(c, "area_max", area_scale * 20.0)
                if lo > hi:
                    lo, hi = hi, lo
                v = float(np.clip(c["area"], lo, hi))
                free_map[(i, "area")] = len(free_vec)
                free_vec.append(v)
                lb.append(lo)
                ub.append(max(hi, lo + 1e-6))

            # Position
            if not c.get("fix_pos") and not (cons.get("pos_ref") or {}).get("ref_id"):
                lo = _opt_float(c, "pos_min", x_min)
                hi = _opt_float(c, "pos_max", x_max)
                if lo > hi:
                    lo, hi = hi, lo
                v = float(np.clip(c["pos"], lo, hi))
                free_map[(i, "pos")] = len(free_vec)
                free_vec.append(v)
                lb.append(lo)
                ub.append(max(hi, lo + 1e-6))

            # FWHM
            if not c.get("fix_fwhm") and not (cons.get("fwhm_ref") or {}).get("ref_id"):
                lo = max(0.05, _opt_float(c, "fwhm_min", 0.2))
                hi = max(lo + 1e-4, _opt_float(c, "fwhm_max", max(8.0, 0.5 * (x_max - x_min))))
                v = float(np.clip(c["fwhm"], lo, hi))
                free_map[(i, "fwhm")] = len(free_vec)
                free_vec.append(v)
                lb.append(lo)
                ub.append(max(hi, lo + 1e-4))

    def eval_envelope(p_vec):
        vals = _resolve_params(p_vec, components, free_map)
        env = np.zeros_like(xr)
        curves = []
        for i, c in enumerate(components):
            a_i, pos_i, fw_i = vals[i]
            curve = a_i * evaluate_lineshape(xr, pos_i, fw_i, c.get("lineshape", "GL(30)"))
            curves.append(curve)
            env += curve
        return vals, env, curves

    if free_vec:
        res = optimize.least_squares(
            lambda p: eval_envelope(p)[1] - y_sub,
            x0=np.asarray(free_vec, dtype=float),
            bounds=(np.asarray(lb, dtype=float), np.asarray(ub, dtype=float)),
            method="trf",
            max_nfev=600,
        )
        best_p = res.x
        nfev = res.nfev
        jac = res.jac
    else:
        best_p = np.asarray([], dtype=float)
        nfev = 1
        jac = None

    vals, env, curves = eval_envelope(best_p)
    residual = y_sub - env
    n_pts = xr.size
    n_free = len(best_p)
    dof = max(1, n_pts - n_free)
    ssr = float(np.sum(residual * residual))
    sst = float(np.sum((y_sub - np.mean(y_sub)) ** 2))
    r2 = 1.0 - ssr / sst if sst > 0 else 1.0

    # Poisson-weighted reduced chi-square (CasaXPS style: sum((I_exp - I_fit)^2 / max(|I_exp|, 1)) / dof)
    weights = np.maximum(np.abs(yr), 1.0)
    chi2 = float(np.sum((residual * residual) / weights))
    reduced_chi2 = chi2 / dof
    res_std = float(np.sqrt(ssr / dof))

    # Parameter standard errors from (J^T J)^-1 * (ssr / dof)
    se_free = np.full(n_free, np.nan)
    if jac is not None and n_free > 0 and n_pts > n_free:
        try:
            jtj = jac.T @ jac
            cov = np.linalg.pinv(jtj) * (ssr / dof)
            diag = np.diag(cov)
            se_free = np.where(diag >= 0, np.sqrt(diag), np.nan)
        except Exception:
            pass

    total_comp_area = max(float(np.sum(vals[:, 0])), 1e-18)
    out_comps = []
    for i, c in enumerate(components):
        a_i, pos_i, fw_i = vals[i]
        se = {}
        for key in ("area", "pos", "fwhm"):
            idx = free_map.get((i, key))
            se[key] = float(se_free[idx]) if idx is not None and np.isfinite(se_free[idx]) else None
        out_comps.append({
            "id": c["id"],
            "name": c.get("name", f"Comp {i + 1}"),
            "lineshape": c.get("lineshape", "GL(30)"),
            "area": float(a_i),
            "pct_area": float(100.0 * a_i / total_comp_area),
            "pos": float(pos_i),
            "fwhm": float(fw_i),
            "errors": se,
            "y": (bgr + curves[i]).tolist(),
        })

    return {
        "x": xr.tolist(),
        "envelope": (bgr + env).tolist(),
        "residual": residual.tolist(),
        "components": out_comps,
        "chi2": chi2,
        "reduced_chi2": reduced_chi2,
        "residual_std": res_std,
        "r2": float(r2),
        "nfev": int(nfev),
    }


# ---------- Quantification ----------

def quantify(items, hv=1486.6, tx_exponent=0.0, eal_exponent=-0.6, use_eal=True):
    """
    Compute Atomic % and Weight % across regions or components:
      corrected_area = area / (RSF * T(KE) * EAL(KE))
    Each item: { name, element, orbital, area, rsf, atomic_mass, pos }
    """
    rows = []
    total_corr = 0.0
    total_mass_weighted = 0.0

    for item in items:
        area = float(item.get("area", 0.0))
        rsf = float(item.get("rsf", 1.0))
        if rsf <= 0:
            rsf = 1.0
        pos_be = float(item.get("pos", 0.0))
        ke = max(hv - pos_be, 10.0)
        tx = (ke / 1000.0) ** tx_exponent if tx_exponent != 0 else 1.0
        eal = (ke / 1000.0) ** eal_exponent if use_eal else 1.0
        corr = max(area, 0.0) / (rsf * tx * eal)
        mass = float(item.get("atomic_mass", 0.0))
        total_corr += corr
        total_mass_weighted += corr * (mass if mass > 0 else 0.0)
        rows.append({
            "name": item.get("name", ""),
            "element": item.get("element", ""),
            "orbital": item.get("orbital", ""),
            "pos": pos_be,
            "area": area,
            "rsf": rsf,
            "tx": tx,
            "eal": eal,
            "corrected_area": corr,
            "atomic_mass": mass,
        })

    for r in rows:
        r["at_pct"] = (100.0 * r["corrected_area"] / total_corr) if total_corr > 0 else 0.0
        mw = r["corrected_area"] * (r["atomic_mass"] if r["atomic_mass"] > 0 else 0.0)
        r["wt_pct"] = (100.0 * mw / total_mass_weighted) if total_mass_weighted > 0 else 0.0

    return {"rows": rows, "total_corrected_area": total_corr}


# ---------- Processing & PCA / SVD ----------

def detect_reference_peak(x_be, y, be_min=280.0, be_max=298.0, target_be=284.8):
    """
    Detect the dominant calibration reference peak (e.g. adventitious C 1s at ~284.8 eV)
    within [be_min, be_max] using Savitzky-Golay smoothing + prominence peak finding
    + 3-point parabolic vertex refinement.
    """
    x_arr = np.asarray(x_be, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    if x_arr.size < 3:
        raise ValueError("Spectrum too short to detect a calibration peak")

    lo, hi = min(float(be_min), float(be_max)), max(float(be_min), float(be_max))
    mask = (x_arr >= lo) & (x_arr <= hi)
    xw, yw = (x_arr[mask], y_arr[mask]) if np.count_nonzero(mask) >= 5 else (x_arr, y_arr)

    order = np.argsort(xw)
    xs, ys = xw[order], yw[order]

    # Light smoothing suppresses shot noise without shifting symmetric peak centers
    y_smooth = ys
    if xs.size >= 7:
        win = min(7 if xs.size >= 25 else 5, xs.size if xs.size % 2 == 1 else xs.size - 1)
        if win >= 5:
            y_smooth = signal.savgol_filter(ys, window_length=win, polyorder=2)

    yrange = float(np.max(y_smooth) - np.min(y_smooth))
    peaks, _ = signal.find_peaks(y_smooth, prominence=max(0.08 * yrange, 1e-6))
    if peaks.size > 0:
        # Dominant prominent peak (for adventitious carbon C-C/C-H dominates over C-O/O-C=O)
        idx = int(peaks[np.argmax(y_smooth[peaks])])
    else:
        idx = int(np.argmax(y_smooth))

    measured_be = float(xs[idx])
    if 0 < idx < xs.size - 1:
        y0, y1, y2 = float(y_smooth[idx - 1]), float(y_smooth[idx]), float(y_smooth[idx + 1])
        denom = y0 - 2.0 * y1 + y2
        if denom < -1e-12:
            delta_idx = float(np.clip(0.5 * (y0 - y2) / denom, -0.5, 0.5))
            step = 0.5 * float(xs[idx + 1] - xs[idx - 1])
            measured_be = float(xs[idx] + delta_idx * step)

    target = float(target_be)
    return {
        "measured_be": measured_be,
        "target_be": target,
        "shift": target - measured_be,
        "intensity": float(ys[idx]),
        "window": [lo, hi],
    }


def process_spectrum(x_be, y, op, params=None):
    x_arr = np.asarray(x_be, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    p = params or {}

    if op == "calibrate":
        shift = float(p.get("shift", 0.0))
        return {"x_be": (x_arr + shift).tolist(), "y": y_arr.tolist(), "shift": shift}

    if op == "detect_peak":
        return detect_reference_peak(
            x_arr,
            y_arr,
            be_min=p.get("be_min", 280.0),
            be_max=p.get("be_max", 298.0),
            target_be=p.get("target_be", 284.8),
        )

    if op == "savgol":
        pts = int(p.get("points", 7))
        if pts % 2 == 0:
            pts += 1
        pts = max(3, min(pts, y_arr.size if y_arr.size % 2 == 1 else y_arr.size - 1))
        order = max(1, min(int(p.get("order", 2)), pts - 1))
        ys = signal.savgol_filter(y_arr, window_length=pts, polyorder=order)
        return {"x_be": x_arr.tolist(), "y": ys.tolist()}

    if op == "differentiate":
        order = np.argsort(x_arr)
        xs, ys = x_arr[order], y_arr[order]
        dy = np.gradient(ys, xs)
        inv = np.empty_like(order)
        inv[order] = np.arange(x_arr.size)
        return {"x_be": x_arr.tolist(), "y": dy[inv].tolist()}

    if op == "integrate":
        order = np.argsort(x_arr)
        xs, ys = x_arr[order], y_arr[order]
        dx = np.diff(xs)
        cum = np.concatenate(([0.0], np.cumsum(0.5 * (ys[:-1] + ys[1:]) * dx)))
        inv = np.empty_like(order)
        inv[order] = np.arange(x_arr.size)
        return {"x_be": x_arr.tolist(), "y": cum[inv].tolist(), "area": float(cum[-1])}

    raise ValueError(f"Unknown processing op: {op}")


def pca_svd_denoise(spectra_matrix, n_factors=2):
    """
    Reconstruct spectra matrix (M spectra x N channels) using top k SVD abstract factors.
    Returns reconstructed matrix and singular values.
    """
    mat = np.asarray(spectra_matrix, dtype=float)
    if mat.ndim != 2 or mat.shape[0] < 2:
        raise ValueError("PCA/SVD requires at least 2 spectra of identical length")
    k = max(1, min(int(n_factors), min(mat.shape)))
    u, s, vt = np.linalg.svd(mat, full_matrices=False)
    recon = (u[:, :k] * s[:k]) @ vt[:k, :]
    return {
        "reconstructed": recon.tolist(),
        "singular_values": s.tolist(),
        "factors_used": k,
        "variance_explained": float(np.sum(s[:k] ** 2) / max(np.sum(s ** 2), 1e-18)),
    }
