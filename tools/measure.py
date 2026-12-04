"""Wanderers measurement helper: the desk's own measurements, computed from a unit's bundle.

These are the numbers the desk recomputes to check an answer (tools/DEFINITIONS.md, and
desk/src/recompute.js, which this file follows line by line). Run it through the tool:

    tools/wanderers.sh measure <unit>

or directly on an unpacked bundle folder:

    python3 tools/measure.py <bundle folder> [--single] [--near BTJD]

What it does: reads lightcurve.csv, candidate.json, star.json and pixels.json from the folder,
computes box statistics with numpy, prints JSON. Nothing else: no network, no files written
(the tool saves the printed result in the unit's folder), nothing imported but numpy and the
standard library. Short enough to read before you run it; please do.

These numbers tie your answer to the data. They are not a reason to skip looking at it: the
verdict, the tests and the probability are yours.
"""

import json
import math
import os
import sys

import numpy as np

MEASURE_VERSION = "2"


def js_round(x):
    """Math.round in JavaScript: halves round up (towards +infinity)."""
    return np.floor(x + 0.5)


def load_lightcurve(path):
    """lightcurve.csv -> columns segment, time, flux, quality (missing or empty values are NaN)."""
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    header = [h.strip() for h in lines[0].split(",")]
    for need in ("segment", "time", "flux", "quality"):
        if need not in header:
            raise ValueError("lightcurve.csv lacks " + need)
    idx = {name: header.index(name) for name in ("segment", "time", "flux", "quality")}
    cols = {name: [] for name in idx}
    for line in lines[1:]:
        if not line:
            continue
        parts = line.split(",")
        for name, i in idx.items():
            v = parts[i] if i < len(parts) else ""
            try:
                cols[name].append(float(v) if v != "" else math.nan)
            except ValueError:
                cols[name].append(math.nan)
    return {name: np.asarray(v, dtype=float) for name, v in cols.items()}


def prepare(cols):
    """Good cadences only (quality 0, finite time and flux), each segment divided by its median."""
    good = (cols["quality"] == 0) & np.isfinite(cols["time"]) & np.isfinite(cols["flux"])
    seg = cols["segment"][good]
    t = cols["time"][good]
    f = cols["flux"][good]
    keys = np.where(np.isfinite(seg), seg, np.inf)  # a missing segment number is one group, as in the desk
    out_t, out_f = [], []
    for k in np.unique(keys):
        m = keys == k
        med = np.median(f[m])
        if not np.isfinite(med) or med == 0:
            continue
        out_t.append(t[m])
        out_f.append(f[m] / med)
    if not out_t:
        return np.array([]), np.array([])
    return np.concatenate(out_t), np.concatenate(out_f)


def combine(epochs):
    """Inverse-variance mean of per-epoch depths -> (depth, error)."""
    if not epochs:
        return math.nan, math.nan
    w = sum(1 / e["variance"] for e in epochs)
    s = sum(e["depth"] / e["variance"] for e in epochs)
    return s / w, math.sqrt(1 / w)


def box_depth(lc, center, period, half_in, out_lo, out_hi):
    """Box depth with a local baseline per transit epoch, combined by inverse variance.

    In transit: |dt| < half_in. Baseline: out_lo < |dt| < out_hi. Depth is positive for a dimming.
    An epoch needs at least 3 points in transit and 6 in the baseline.
    """
    t, f = lc
    dt = t - center
    if period:
        n = js_round(dt / period)
        dt = dt - n * period
    else:
        n = np.zeros_like(dt)
    a = np.abs(dt)
    near = a < out_hi
    n, a, f = n[near], a[near], f[near]
    ins = a < half_in
    outs = ~ins & (a > out_lo)
    keys, inv = np.unique(n, return_inverse=True)
    m = len(keys)
    ni = np.bincount(inv, weights=ins, minlength=m)
    no = np.bincount(inv, weights=outs, minlength=m)
    si = np.bincount(inv, weights=np.where(ins, f, 0.0), minlength=m)
    so = np.bincount(inv, weights=np.where(outs, f, 0.0), minlength=m)
    qi = np.bincount(inv, weights=np.where(ins, f * f, 0.0), minlength=m)
    qo = np.bincount(inv, weights=np.where(outs, f * f, 0.0), minlength=m)
    epochs = []
    for j in range(m):
        if ni[j] < 3 or no[j] < 6:
            continue
        mi = si[j] / ni[j]
        mo = so[j] / no[j]
        vi = max((qi[j] - ni[j] * mi * mi) / (ni[j] - 1), 0.0)
        vo = max((qo[j] - no[j] * mo * mo) / (no[j] - 1), 0.0)
        v = vi / ni[j] + vo / no[j]
        if not v > 0:
            continue
        epochs.append({"n": int(keys[j]), "depth": float(mo - mi), "variance": float(v)})
    depth, err = combine(epochs)
    return depth, err, epochs


TRAP = {"HALF_WIN": 2.5, "BIN": 0.05, "BASE_LO": 1.3, "T14_MIN": 0.3, "T14_STEPS": 111, "T14_STEP": 0.02, "FRACS": 9}


def trapezoid_t14(lc, t0, period, dur):
    """Total duration T14 (days) by a grid trapezoid fit on the folded, binned light curve, or None when unreliable.

    Fold at the period, keep |dt| < 2.5 D, bin at D/20, baseline = median of the bins with |dt| > 1.3 D; try T14 from
    0.30 to 2.50 D (step 0.02 D) and ingress+egress shares 0.1 to 0.9, depth by weighted least squares, keep the lowest
    chi-squared. None with fewer than 20 filled bins or 5 baseline bins, no positive depth, or the best T14 at a grid end.
    """
    t, f = lc
    nb = int(round(2 * TRAP["HALF_WIN"] / TRAP["BIN"]))
    dt = t - t0
    if period:
        dt = dt - js_round(dt / period) * period
    x = dt / dur
    sel = np.abs(x) < TRAP["HALF_WIN"]
    k = np.minimum(nb - 1, np.floor((x[sel] + TRAP["HALF_WIN"]) / TRAP["BIN"]).astype(int))
    n = np.bincount(k, minlength=nb).astype(float)
    s = np.bincount(k, weights=f[sel], minlength=nb)
    filled = n > 0
    xc = -TRAP["HALF_WIN"] + (np.arange(nb) + 0.5) * TRAP["BIN"]
    xc, cnt = xc[filled], n[filled]
    mean = s[filled] / cnt
    base = mean[np.abs(xc) > TRAP["BASE_LO"]]
    if len(base) < 5 or len(xc) < 20:
        return None
    y = np.median(base) - mean
    a = np.abs(xc)
    best = None
    for i in range(TRAP["T14_STEPS"]):
        t14 = round((TRAP["T14_MIN"] + i * TRAP["T14_STEP"]) * 100) / 100
        for j in range(1, TRAP["FRACS"] + 1):
            frac = j / 10
            half = t14 / 2
            ing = max(frac, 1e-3) * half
            m = np.where(a <= half - ing, 1.0, np.where(a < half, (half - a) / ing, 0.0))
            mm = float(np.sum(cnt * m * m))
            if not mm > 0:
                continue
            dep = float(np.sum(cnt * m * y)) / mm
            if not dep > 0:
                continue
            chi = float(np.sum(cnt * (y - dep * m) ** 2))
            if best is None or chi < best[0]:
                best = (chi, i, t14)
    if best is None or best[1] == 0 or best[1] == TRAP["T14_STEPS"] - 1:
        return None
    return best[2] * dur


CENTROID_R = 3
CENTROID_PEAK_SNR = 4
CENTROID_MAX_ERR = 0.2


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def centroid_offset(pixels):
    """Mean distance (pixels) from the target to the weighted centroid of each difference image.

    Uses pixels with a positive value and signal-to-noise above 2; an image needs at least 3 of them.
    """
    if not isinstance(pixels, list) or not pixels:
        return None
    offsets = []
    for img in pixels:
        if not isinstance(img, dict):
            continue
        d = img.get("diff_image")
        e = img.get("diff_err")
        target = img.get("target")
        if not isinstance(d, list) or not target:
            continue
        passing = []
        for y, row in enumerate(d):
            if not isinstance(row, list):
                continue
            for x, v in enumerate(row):
                if not (_num(v) and v > 0):
                    continue
                err = None
                if isinstance(e, list) and y < len(e) and isinstance(e[y], list) and x < len(e[y]):
                    ev = e[y][x]
                    if _num(ev) and ev > 0:
                        err = ev
                if err is not None and v / err < 2:
                    continue
                passing.append((x, y, v, v / err if err is not None else v, err))
        # only pixels within CENTROID_R of the strongest one count (stray edge noise can't drag the centroid)
        peak = None
        for p in passing:
            if peak is None or p[3] > peak[3]:
                peak = p
        # the strongest pixel must be clearly real where errors are given, or this image gives no centroid
        if peak is None or (isinstance(e, list) and e and peak[3] < CENTROID_PEAK_SNR):
            continue
        sw = sx = sy = 0.0
        npix = 0
        used = []
        for x, y, v, _snr, err in passing:
            if math.hypot(x - peak[0], y - peak[1]) > CENTROID_R:
                continue
            sw += v
            sx += v * x
            sy += v * y
            npix += 1
            used.append((x, y, err))
        # the centroid's own first-order error; an image uncertain by more than CENTROID_MAX_ERR px is left out
        if isinstance(e, list) and e and sw > 0:
            cx, cy = sx / sw, sy / sw
            q = sum(err * err * ((x - cx) ** 2 + (y - cy) ** 2) for x, y, err in used if err is not None)
            if math.sqrt(q) / sw > CENTROID_MAX_ERR:
                continue
        if sw > 0 and npix >= 3:
            offsets.append(math.hypot(sx / sw - float(target["x"]), sy / sw - float(target["y"])))
    if not offsets:
        return None
    return sum(offsets) / len(offsets)


def _float(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return math.nan
    return x


def compute(folder, single=None, near_btjd=None, quantity=None):
    """All of the desk's reference values for the bundle in `folder`, as {name: {value, uncertainty}}."""
    def read_json(name, default):
        p = os.path.join(folder, name)
        if not os.path.exists(p):
            return default
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)

    cand = read_json("candidate.json", None)
    if cand is None:
        raise ValueError("candidate.json is missing")
    star = read_json("star.json", {})
    pixels = read_json("pixels.json", None)
    lc = prepare(load_lightcurve(os.path.join(folder, "lightcurve.csv")))

    period = _float(cand.get("period_days"))
    is_single = bool(single) or not (period > 0)
    P = None if is_single else period
    t0 = _float(cand.get("epoch_btjd"))
    dur = _float(cand.get("duration_hours")) / 24
    refs = {}

    def put(name, value, unc):
        if value is not None and math.isfinite(value):
            refs[name] = {"value": value, "uncertainty": unc if unc is not None and math.isfinite(unc) else None}

    d, e, _ = box_depth(lc, t0, P, 0.25 * dur, 0.75 * dur, 2.5 * dur)
    put("depth_ppm", d * 1e6, e * 1e6)

    # Duration: the grid trapezoid T14 (None when the fit is unreliable).
    t14 = trapezoid_t14(lc, t0, P, dur)
    best = {"w": t14} if t14 else None
    if best:
        put("duration_h", best["w"] * 24, 0.1 * best["w"] * 24)

    if P:
        _, _, epochs = box_depth(lc, t0, P, 0.4 * dur, 0.75 * dur, 2.5 * dur)
        groups = {0: [], 1: []}
        for ep in epochs:
            groups[abs(ep["n"]) % 2].append(ep)
        if groups[0] and groups[1]:
            ce = combine(groups[0])
            co = combine(groups[1])
            diff = abs(co[0] - ce[0])
            # Noise-aware errors: scale by the scatter of per-transit depths around their own parity's mean.
            chi2 = 0.0
            n_tr = 0
            for g, c in ((groups[0], ce), (groups[1], co)):
                for ep in g:
                    chi2 += (ep["depth"] - c[0]) ** 2 / ep["variance"]
                    n_tr += 1
            s = max(1.0, math.sqrt(chi2 / (n_tr - 2))) if n_tr >= 4 else 1.0
            err = math.hypot(co[1], ce[1]) * s
            put("odd_even_depth_diff_ppm", diff * 1e6, err * 1e6)
            put("odd_even_sigma", diff / err, None)
        sd, se, sep = box_depth(lc, t0 + P / 2, P, 0.4 * dur, 0.75 * dur, 2.5 * dur)
        # Noise-aware error, as for odd/even: scaled by the scatter of the per-epoch phase-0.5 depths.
        sec_scale = 1.0
        if len(sep) >= 4:
            chi2 = sum((ep["depth"] - sd) ** 2 / ep["variance"] for ep in sep)
            sec_scale = max(1.0, math.sqrt(chi2 / (len(sep) - 1)))
        put("secondary_depth_ppm", sd * 1e6, se * sec_scale * 1e6)

        mass = _float(star.get("mass_msun")) if isinstance(star, dict) else math.nan
        radius = _float(star.get("radius_rsun")) if isinstance(star, dict) else math.nan
        rho = mass / radius ** 3 if radius and math.isfinite(radius) else math.nan
        if best and rho > 0:
            t_circ = 13 * (P / 365.25) ** (1 / 3) * (1 / rho) ** (1 / 3)
            put("duration_vs_density_ratio", best["w"] * 24 / t_circ, None)

    if quantity == "mid_transit_time_btjd" and near_btjd is not None and math.isfinite(near_btjd):
        n = js_round((near_btjd - t0) / P) if P else 0
        c = t0 + n * (P or 0)
        top = None
        for k in range(-60, 61):
            o = (k / 100) * dur
            bd, be, _ = box_depth(lc, c + o, None, 0.5 * dur, 0.75 * dur, 2.5 * dur)
            if math.isfinite(bd) and (top is None or bd > top["depth"]):
                top = {"t": c + o, "depth": bd, "err": be}
        if top:
            snr = max(top["depth"] / top["err"], 1)
            put("mid_transit_time_btjd", float(top["t"]), dur / (2 * snr))

    off = centroid_offset(pixels)
    if off is not None:
        put("centroid_offset_px", off, None)
    return refs


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argv else 2
    folder = argv[0]
    single = "--single" in argv
    near = None
    if "--near" in argv:
        i = argv.index("--near")
        near = float(argv[i + 1])
    refs = compute(folder, single=single, near_btjd=near, quantity="mid_transit_time_btjd" if near is not None else None)
    print(json.dumps({"measure_version": MEASURE_VERSION, "values": refs}, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
