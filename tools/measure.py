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

MEASURE_VERSION = "4"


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


OFFSET = {"STEP": 0.1, "K": 5, "GAIN": 2.0}


def epoch_offset(lc, t0, period, dur):
    """How far the stacked dip sits from T0, in durations (a multiple of 0.1 from -0.5 to 0.5; 0 = on T0).

    The box depth over the whole duration (|dt| < D/2, baseline 0.75 D < |dt| < 2.5 D, every transit combined) at
    centres T0 + k D/10 for k = 0, -1, 1, -2, 2, ... -5, 5, in that order; the strongest (depth / error) is kept only
    when it is strictly stronger than every centre before it. The result is k/10 when the strongest beats the box at T0
    by GAIN or more, else 0 (and 0 when the box at T0 has no value).
    """
    def snr_at(k):
        d, e, _ = box_depth(lc, t0 + k * OFFSET["STEP"] * dur, period, 0.5 * dur, 0.75 * dur, 2.5 * dur)
        return d / e if math.isfinite(d) and math.isfinite(e) and e > 0 else None

    s0 = snr_at(0)
    if s0 is None:
        return 0.0
    best_k, best = 0, s0
    for i in range(1, OFFSET["K"] + 1):
        for k in (-i, i):
            s = snr_at(k)
            if s is not None and s > best:
                best_k, best = k, s
    return best_k * OFFSET["STEP"] if best >= s0 + OFFSET["GAIN"] else 0.0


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


LS = {"BIN_D": 10 / 1440, "MIN_POINTS": 50, "MIN_BINS": 50, "MIN_SPAN_D": 2, "PMIN_D": 0.05, "PMAX_FRAC": 1 / 3,
      "OVERSAMPLE": 5, "MAX_FREQS": 200000}


def ls_peak(cols, t0, P, dur):
    """The light curve's strongest periodicity by the fixed rule in tools/DEFINITIONS.md ("ls_peak"); the twin of
    desk/src/recompute.js lsPeak. Returns {period_d, amplitude_ppm, power} or None.

    Per segment: good cadences / the segment's median; cadences within one duration of a predicted transit centre
    dropped; a least-squares line removed; 10-minute bins. Segments need 50 cadences, 50 bins and a 2-day span.
    Frequencies 1/Pmax to 1/0.05 d^-1 in steps of 1/(5 x the longest span), Pmax a third of that span. Generalised
    Lomb-Scargle per segment, averaged weighted by bins; the highest local maximum, its period refined by a parabola.
    """
    good = (cols["quality"] == 0) & np.isfinite(cols["time"]) & np.isfinite(cols["flux"])
    idx_all = np.nonzero(good)[0]
    seg = cols["segment"][idx_all]
    keys = np.where(np.isfinite(seg), seg, np.inf)  # a missing segment number is one group, as in the desk
    groups = [idx_all[keys == k] for k in np.unique(keys)]
    series = []
    for idx in sorted(groups, key=lambda g: (float(cols["time"][g].min()), int(g[0]))):
        med = float(np.median(cols["flux"][idx]))
        if not math.isfinite(med) or med == 0:
            continue
        t = cols["time"][idx]
        if dur > 0 and math.isfinite(t0):
            dt = t - t0
            if P:
                dt = dt - js_round(dt / P) * P
            keep = np.abs(dt) >= dur
        else:
            keep = np.ones(len(t), bool)
        k_idx = idx[keep]
        if len(k_idx) < LS["MIN_POINTS"]:
            continue
        k_idx = k_idx[np.lexsort((k_idx, cols["time"][k_idx]))]
        tk = cols["time"][k_idx]
        fk = cols["flux"][k_idx] / med
        x = tk - tk[0]
        n = len(x)
        st, sf, stt, stf = float(np.sum(x)), float(np.sum(fk)), float(np.sum(x * x)), float(np.sum(x * fk))
        den = n * stt - st * st
        slope = (n * stf - st * sf) / den if den > 0 else 0.0
        icpt = (sf - slope * st) / n
        b = np.floor(x / LS["BIN_D"]).astype(np.int64)
        keys, inv = np.unique(b, return_inverse=True)
        cnt = np.bincount(inv)
        bt = np.bincount(inv, weights=tk) / cnt
        by = np.bincount(inv, weights=fk - (icpt + slope * x)) / cnt
        span = float(bt[-1] - bt[0]) if len(bt) else 0.0
        if len(bt) >= LS["MIN_BINS"] and span >= LS["MIN_SPAN_D"]:
            series.append((bt, by, span))
    if not series:
        return None
    tref = series[0][0][0]
    longest = max(s[2] for s in series)
    fmin = 1 / (LS["PMAX_FRAC"] * longest)
    fmax = 1 / LS["PMIN_D"]
    df = 1 / (LS["OVERSAMPLE"] * longest)
    if not fmax > fmin:
        return None
    nf = min(LS["MAX_FREQS"], math.floor((fmax - fmin) / df) + 1)
    freqs = fmin + np.arange(nf) * df
    power = np.zeros(nf)
    amp = np.zeros(nf)
    total = sum(len(s[0]) for s in series)
    for bt, by, _ in series:
        N = len(bt)
        w = N / total
        y = by - np.mean(by)
        YY = float(np.mean(y * y))
        if not YY > 0:
            continue
        x = bt - tref
        # exp(2 pi i f x) for the chunk's frequencies, each row the last times exp(2 pi i df x) (as recompute.js rotates
        # cos and sin), started afresh from exp(2 pi i f_a x) each chunk; sums as matrix-vector products; cos^2, sin^2
        # and cos sin from Z^2 (double angles). About 10 times faster than cos and sin of every point at every frequency.
        step = np.exp(2j * math.pi * df * x)
        mean_w = np.full(N, 1.0 / N)
        y_w = y / N
        for a in range(0, nf, 512):
            k = min(512, nf - a)
            Z = np.empty((k, N), dtype=complex)
            Z[0] = np.exp(2j * math.pi * freqs[a] * x)
            Z[1:] = step
            np.cumprod(Z, axis=0, out=Z)
            m1 = Z @ mean_w
            my = Z @ y_w
            m2 = np.einsum("ij,ij->i", Z, Z) / N
            C, S, YC, YS = m1.real, m1.imag, my.real, my.imag
            CC = 0.5 + 0.5 * m2.real - C * C
            SS = 0.5 - 0.5 * m2.real - S * S
            CS = 0.5 * m2.imag - C * S
            D = CC * SS - CS * CS
            ok = D > 0
            Ds = np.where(ok, D, 1.0)
            power[a:a + k] += np.where(ok, w * (SS * YC * YC + CC * YS * YS - 2 * CS * YC * YS) / (YY * Ds), 0.0)
            amp[a:a + k] += np.where(ok, w * np.hypot((YC * SS - YS * CS) / Ds, (YS * CC - YC * CS) / Ds), 0.0)
    if nf < 3:
        return None
    k = np.arange(1, nf - 1)
    peaks = k[(power[k] > power[k - 1]) & (power[k] >= power[k + 1])]
    if not len(peaks):
        return None
    best = int(peaks[np.argmax(power[peaks])])
    den = power[best - 1] - 2 * power[best] + power[best + 1]
    shift = max(-0.5, min(0.5, 0.5 * (power[best - 1] - power[best + 1]) / den)) if den != 0 else 0.0
    return {"period_d": 1 / (fmin + (best + shift) * df), "amplitude_ppm": float(amp[best] * 1e6), "power": float(power[best])}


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
    cols = load_lightcurve(os.path.join(folder, "lightcurve.csv"))
    lc = prepare(cols)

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

    # Duration: the grid trapezoid T14 (None when the fit is unreliable), centred on T0, so None too when the stacked
    # dip sits a tenth of a duration or more off T0 (version 4): a symmetric fit then stretches to cover it.
    t14 = trapezoid_t14(lc, t0, P, dur)
    if t14 and epoch_offset(lc, t0, P, dur) != 0:
        t14 = None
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
    ls = ls_peak(cols, t0, P, dur)
    if ls:
        put("ls_peak_period_d", ls["period_d"], None)
        put("ls_peak_amplitude_ppm", ls["amplitude_ppm"], None)
    return refs


TIMING = {"WINDOW_D": 3, "WINDOW_P": 0.5, "LIST_P": 0.1, "HALF_IN": 0.5, "OUT_LO": 0.75, "OUT_HI": 2.5, "BINS_IN": 10,
          "BINS_WIN": 40, "MAX_LISTED": 400, "OUTLIER_X": 4, "OUTLIER_SNR": 5, "SEG_SNR": 5, "SEG_GAIN": 3,
          "PRED_MAX": 2, "SEG_PRED_MAX": 3,
          "SEG_MIN": 2, "SIDE_N": 3, "SIDE_MIN": 0.5, "DUMP_BIT": 32, "GAP_H": 1, "GAP_X": 5, "DUMP_D": 2.5, "EDGE_D": 1}


def timing_of(lc, t0, P, dur, depth_ref=None, segments=None, breaks=None):
    """Per-transit timing: context, not a checked measurement (desk/src/recompute.js timingOf, line by line).

    For each predicted transit with data near it (within max(3 D, 0.1 P); 3 D for a single dip), searched over a
    window of +-max(3 D, 0.5 P), so that neighbouring windows meet halfway between transits and don't overlap (unless
    P < 6 D): the share of the transit (10 bins over |dt| < D/2) and of the window (40 bins) holding data, the box dip
    at the predicted time, and the strongest box dip in the window (centres every D/10; in transit |t - c| < D/2,
    baseline 0.75 D < |t - c| < 2.5 D, at least 3 and 6 points; strongest = highest depth/error; off the predicted
    time, only boxes with no break (breaks: {dumps, edges} from timing_breaks: no dump within DUMP_D durations of
    their centre, no gap edge within EDGE_D), at least SIDE_N cadences of baseline each side, and dip-shaped: each
    side's level, carried to the in-transit mean time with the gentler of the two sides' own slopes, at least SIDE_MIN
    x the depth above the in-transit mean). `shifted`: the transit is at least half covered, yet that dip is at least
    D away (not at the window's edge), at 3 sigma or more, 2 sigma or more above the dip at the predicted time, and
    0.5 to 2 times depth_ref (when given). Dips that sit hours off at the same offset in several transits mean the
    ephemeris has drifted (VETTING "When the transits don't line up").

    Outliers: covered transits whose dip at the predicted time is 4 x the median covered dip or more (depth_ref when
    that median isn't positive), at 5 sigma or more. Per segment (segments: [{segment, lo, hi}]): the covered transits
    stacked at each offset (inverse-variance mean, the sides too; the best offset is dip-shaped); with 2 or more of them,
    shifted when the best offset is at least D away (not at the edge),
    at 5 sigma or more, 3 sigma above the stack at the predicted times, and 0.5 to 2 x depth_ref.
    """
    T = TIMING
    t_all, f_all = lc
    order = np.argsort(t_all, kind="stable")
    t = t_all[order]
    g = f_all[order] - 1
    if not len(t) or not dur > 0 or not math.isfinite(t0):
        return {"window_h": None, "step_h": None, "transits": [], "segments": [], "listed_all": True}
    W = max(T["WINDOW_D"] * dur, T["WINDOW_P"] * P) if P else T["WINDOW_D"] * dur
    # Listing keeps the narrower reach, so a wider search adds no uncovered transits and MAX_LISTED drops no covered ones.
    L = max(T["WINDOW_D"] * dur, T["LIST_P"] * P) if P else T["WINDOW_D"] * dur
    out = {"window_h": W * 24, "step_h": (dur * 24) / 10, "transits": [], "listed_all": True}
    K = math.floor((10 * W) / dur)
    ks = np.arange(-K, K + 1, dtype=float)
    offs = (ks * dur) / 10

    def box(cx, c0):
        """Box dips at the centres c0 + cx (cx: an array of offsets) -> arrays (depth, variance, snr, left, right), NaN
        where there are too few points. Offsets, not times, so a cadence on a box's edge falls the same side as in
        recompute.js.

        The baseline is a least-squares line through the baseline cadences (0.75 to 2.5 D either side), taken at the
        in-transit cadences' mean time, so a trend across the window (untreated QLP and FFI flux drifts by percents a
        day) doesn't read as a dip. Sums over the transit window, times from c0 (the predicted time), kept well
        conditioned (desk/src/recompute.js timingOf, line by line)."""
        lo = np.searchsorted(t, c0 - W - T["OUT_HI"] * dur, "left")
        hi = np.searchsorted(t, c0 + W + T["OUT_HI"] * dur, "right")
        x = t[lo:hi] - c0
        y = g[lo:hi]
        P1 = np.concatenate([[0.0], np.cumsum(np.ones(len(x)))])
        PX = np.concatenate([[0.0], np.cumsum(x)])
        PXX = np.concatenate([[0.0], np.cumsum(x * x)])
        PY = np.concatenate([[0.0], np.cumsum(y)])
        PXY = np.concatenate([[0.0], np.cumsum(x * y)])
        PYY = np.concatenate([[0.0], np.cumsum(y * y)])
        h = T["HALF_IN"] * dur
        i0 = np.searchsorted(x, cx - h, "right")
        i1 = np.searchsorted(x, cx + h, "left")
        a0 = np.searchsorted(x, cx - T["OUT_HI"] * dur, "right")
        a1 = np.searchsorted(x, cx - T["OUT_LO"] * dur, "left")
        b0 = np.searchsorted(x, cx + T["OUT_LO"] * dur, "right")
        b1 = np.searchsorted(x, cx + T["OUT_HI"] * dur, "left")
        rng = lambda A, u, v: A[v] - A[u]  # noqa: E731
        out2 = lambda A: rng(A, a0, a1) + rng(A, b0, b1)  # noqa: E731
        ni, sxi, syi, syyi = rng(P1, i0, i1), rng(PX, i0, i1), rng(PY, i0, i1), rng(PYY, i0, i1)
        no, sx, sxx, sy, sxy, syy = out2(P1), out2(PX), out2(PXX), out2(PY), out2(PXY), out2(PYY)
        ok = (ni >= 3) & (no >= 6)
        ni_s = np.where(ok, ni, 3.0)
        no_s = np.where(ok, no, 6.0)
        xo = sx / no_s
        sxx_c = sxx - no_s * xo * xo
        ok &= sxx_c > 0
        sxx_s = np.where(ok, sxx_c, 1.0)
        slope = (sxy - no_s * xo * (sy / no_s)) / sxx_s
        icpt = sy / no_s - slope * xo
        xi = sxi / ni_s
        mi = syi / ni_s
        base = icpt + slope * xi
        rss = np.maximum(syy - icpt * sy - slope * sxy, 0.0)
        vo = rss / (no_s - 2)
        vi = np.maximum((syyi - ni_s * mi * mi) / (ni_s - 1), 0.0)
        v = vi / ni_s + vo * (1 / no_s + (xi - xo) ** 2 / sxx_s)
        ok &= v > 0
        depth = np.where(ok, base - mi, np.nan)
        snr = np.where(ok, (base - mi) / np.sqrt(np.where(ok, v, 1.0)), np.nan)
        # Shape: each side's level carried to the in-transit mean time with the gentler of the two sides' own slopes,
        # less the in-transit mean (NaN when a side has fewer than SIDE_N cadences).
        nl, nr = rng(P1, a0, a1), rng(P1, b0, b1)
        sides = ok & (nl >= T["SIDE_N"]) & (nr >= T["SIDE_N"])
        nl_s = np.where(sides, nl, 1.0)
        nr_s = np.where(sides, nr, 1.0)
        xl, yl = rng(PX, a0, a1) / nl_s, rng(PY, a0, a1) / nl_s
        xr, yr = rng(PX, b0, b1) / nr_s, rng(PY, b0, b1) / nr_s
        lxx = rng(PXX, a0, a1) - nl_s * xl * xl
        rxx = rng(PXX, b0, b1) - nr_s * xr * xr
        sides &= (lxx > 0) & (rxx > 0)
        ls = (rng(PXY, a0, a1) - nl_s * xl * yl) / np.where(sides, lxx, 1.0)
        rs = (rng(PXY, b0, b1) - nr_s * xr * yr) / np.where(sides, rxx, 1.0)
        sl = np.where(np.abs(ls) <= np.abs(rs), ls, rs)
        left = np.where(sides, yl + sl * (xi - xl) - mi, np.nan)
        right = np.where(sides, yr + sl * (xi - xr) - mi, np.nan)
        return depth, np.where(ok, v, np.nan), snr, left, right

    def seg_of(c):
        if not segments:
            return None
        best = None
        for s in segments:
            d = s["lo"] - c if c < s["lo"] else (c - s["hi"] if c > s["hi"] else 0)
            if best is None or d < best[0]:
                best = (d, s["segment"])
        return best[1]

    dumps = np.asarray((breaks or {}).get("dumps", []), dtype=float)
    edges = np.asarray((breaks or {}).get("edges", []), dtype=float)

    def near(a, cc, w):
        if not len(a):
            return np.zeros(len(cc), dtype=bool)
        i = np.searchsorted(a, cc - w, "right")
        return (i < len(a)) & (a[np.minimum(i, len(a) - 1)] < cc + w)

    def near_break(cc):
        """A dump within DUMP_D durations of each centre in cc, or a gap edge within EDGE_D (recompute.js nearBreak)."""
        return near(dumps, cc, T["DUMP_D"] * dur) | near(edges, cc, T["EDGE_D"] * dur)

    def shaped(depth, left, right):
        with np.errstate(invalid="ignore"):
            return np.isfinite(left) & (left >= T["SIDE_MIN"] * depth) & (right >= T["SIDE_MIN"] * depth)

    zero = ks == 0
    scans = []

    def share(lo, width, bins):
        i0 = np.searchsorted(t, lo, "left")
        i1 = np.searchsorted(t, lo + width, "left")
        k = np.minimum(bins - 1, np.floor((t[i0:i1] - lo) / (width / bins)).astype(int))
        return len(np.unique(k)) / bins

    n_lo = math.ceil((t[0] - L - t0) / P) if P else 0
    n_hi = math.floor((t[-1] + L - t0) / P) if P else 0
    for n in range(n_lo, n_hi + 1):
        c = t0 + n * (P or 0)
        if np.searchsorted(t, c + L, "left") - np.searchsorted(t, c - L, "right") <= 0:
            continue
        if len(out["transits"]) >= T["MAX_LISTED"]:
            out["listed_all"] = False
            break
        pd, _, ps, _, _ = box(np.array([0.0]), c)
        depth, var, snr, left, right = box(offs, c)
        # Off the predicted time: only boxes clear of breaks and with a side of baseline each way.
        use = np.isfinite(snr) & (zero | (np.isfinite(left) & ~near_break(c + offs)))
        depth, var, snr = (np.where(use, a, np.nan) for a in (depth, var, snr))
        left, right = (np.where(use & ~zero, a, np.nan) for a in (left, right))
        scans.append((depth, var, left, right))
        top = None
        cand_top = use & (zero | shaped(depth, left, right))
        if np.any(cand_top):
            j = int(np.argmax(np.where(cand_top, snr, -np.inf)))
            top = {"k": int(ks[j]), "o": float(offs[j]), "depth": float(depth[j]), "snr": float(snr[j])}
        pred = {"depth": float(pd[0]), "snr": float(ps[0])} if math.isfinite(ps[0]) else None
        coverage = share(c - T["HALF_IN"] * dur, dur, T["BINS_IN"])
        ratio = top["depth"] / depth_ref if (depth_ref is not None and depth_ref > 0 and top) else None
        shifted = bool(top and coverage >= 0.5 and abs(top["o"]) >= dur and abs(top["k"]) < K and top["snr"] >= 3
                       and (pred["snr"] if pred else 0) < T["PRED_MAX"]
                       and top["snr"] >= (pred["snr"] if pred else 0) + 2 and (ratio is None or 0.5 <= ratio <= 2))
        out["transits"].append({
            "n": n,
            "t_pred_btjd": float(c),
            "segment": seg_of(c),
            "coverage": coverage,
            "window_coverage": share(c - W, 2 * W, T["BINS_WIN"]),
            "depth_pred_ppm": pred["depth"] * 1e6 if pred else None,
            "snr_pred": pred["snr"] if pred else None,
            "dip_offset_h": top["o"] * 24 if top else None,
            "dip_depth_ppm": top["depth"] * 1e6 if top else None,
            "dip_snr": top["snr"] if top else None,
            "shifted": shifted,
            "outlier": False,
        })

    covered = [x for x in out["transits"] if x["coverage"] >= 0.5 and x["depth_pred_ppm"] is not None]
    med = _median(sorted(x["depth_pred_ppm"] for x in covered)) if len(covered) >= 3 else None
    ref = med if med is not None and med > 0 else (depth_ref * 1e6 if depth_ref is not None and depth_ref > 0 else None)
    out["outlier_reference_ppm"] = ref
    if ref is not None:
        for x in covered:
            x["outlier"] = bool(x["depth_pred_ppm"] >= T["OUTLIER_X"] * ref and x["snr_pred"] >= T["OUTLIER_SNR"])

    groups = {}
    for i, x in enumerate(out["transits"]):
        if x["coverage"] < 0.5:
            continue
        groups.setdefault("none" if x["segment"] is None else str(x["segment"]), (x["segment"], []))[1].append(i)
    out["segments"] = []
    for seg, idx in groups.values():
        sw = np.zeros(2 * K + 1)
        sd = np.zeros(2 * K + 1)
        sl = np.zeros(2 * K + 1)
        sr = np.zeros(2 * K + 1)
        for i in idx:
            d, v, lft, rgt = scans[i]
            ok = np.isfinite(v)
            v1 = np.where(ok, v, 1.0)
            sw = sw + np.where(ok, 1 / v1, 0.0)
            sd = sd + np.where(ok, np.where(ok, d, 0.0) / v1, 0.0)
            side = ok & ~zero
            sl = sl + np.where(side, np.where(side, lft, 0.0) / v1, 0.0)
            sr = sr + np.where(side, np.where(side, rgt, 0.0) / v1, 0.0)
        has = sw > 0
        sw1 = np.where(has, sw, 1.0)
        snr = np.where(has, sd / np.sqrt(sw1), -np.inf)
        cand_best = has & (zero | shaped(np.where(has, sd / sw1, np.nan), np.where(has & ~zero, sl / sw1, np.nan), sr / sw1))
        best = at0 = None
        if cand_best.any():
            j = int(np.argmax(np.where(cand_best, snr, -np.inf)))
            best = {"k": j - K, "depth": float(sd[j] / sw[j]), "snr": float(snr[j])}
        if has[K]:
            at0 = {"depth": float(sd[K] / sw[K]), "snr": float(snr[K])}
        ratio = best["depth"] / depth_ref if (best and depth_ref is not None and depth_ref > 0) else None
        o = (best["k"] * dur) / 10 if best else None
        out["segments"].append({
            "segment": seg,
            "transits": len(idx),
            "offset_h": o * 24 if best else None,
            "depth_ppm": best["depth"] * 1e6 if best else None,
            "snr": best["snr"] if best else None,
            "depth_pred_ppm": at0["depth"] * 1e6 if at0 else None,
            "snr_pred": at0["snr"] if at0 else None,
            "shifted": bool(best and len(idx) >= T["SEG_MIN"] and abs(o) >= dur and abs(best["k"]) < K and best["snr"] >= T["SEG_SNR"]
                            and (at0["snr"] if at0 else 0) < T["SEG_PRED_MAX"]
                            and best["snr"] >= (at0["snr"] if at0 else 0) + T["SEG_GAIN"]
                            and (ratio is None or 0.5 <= ratio <= 2)),
        })
    return out


def timing_breaks(cols):
    """The times the shift search keeps clear of, each list sorted (desk/src/recompute.js timingBreaks): "dumps", every
    momentum dump (quality bit 32, the reaction-wheel desaturation), and "edges", both edges of every gap between good
    cadences longer than GAP_H hours and GAP_X times the median spacing of good cadences."""
    T = TIMING
    t, q, f = cols["time"], cols["quality"], cols["flux"]
    fin = np.isfinite(t)
    qf = np.isfinite(q)
    dump = fin & qf & ((np.where(qf, q, 0).astype(np.int64) & T["DUMP_BIT"]) != 0)
    edges = []
    good = np.sort(t[fin & (q == 0) & np.isfinite(f)])
    if len(good) > 1:
        gaps = np.diff(good)
        lim = max(T["GAP_H"] / 24, T["GAP_X"] * _median(sorted(gaps.tolist())))
        for i in np.nonzero(gaps > lim)[0]:
            edges += [float(good[i]), float(good[i + 1])]
    return {"dumps": sorted(float(x) for x in t[dump]), "edges": edges}


def segment_spans(cols):
    """Each segment's span of good cadences, in order of its first time (desk/src/recompute.js segmentSpans)."""
    good = (cols["quality"] == 0) & np.isfinite(cols["time"]) & np.isfinite(cols["flux"])
    spans = {}
    for s, t in zip(cols["segment"][good], cols["time"][good]):
        label = (int(s) if float(s).is_integer() else float(s)) if math.isfinite(s) else None
        x = spans.get(str(label))
        if x is None:
            spans[str(label)] = {"segment": label, "lo": float(t), "hi": float(t)}
        else:
            x["lo"] = min(x["lo"], float(t))
            x["hi"] = max(x["hi"], float(t))
    return sorted(spans.values(), key=lambda x: x["lo"])


def _median(s):
    m = len(s)
    return s[(m - 1) // 2] if m % 2 else (s[m // 2 - 1] + s[m // 2]) / 2


def timing_summary(transits, dur_h, segments=()):
    """Counts, and the largest group of shifted transits whose offsets lie within dur_h of each other (the first in
    offset order on a tie), with its median offset: negative = the dips come early."""
    off = sorted(x["dip_offset_h"] for x in transits if x["shifted"])
    best = (0, 0)
    j = 0
    for i in range(len(off)):
        while j < len(off) and off[j] - off[i] <= dur_h:
            j += 1
        if j - i > best[1] - best[0]:
            best = (i, j)
    group = off[best[0]:best[1]]
    return {
        "predicted_with_data": len(transits),
        "covered": sum(1 for x in transits if x["coverage"] >= 0.5),
        "shifted": len(off),
        "shifted_group": len(group),
        "shifted_group_offset_h": _median(group) if group else None,
        "outliers": sum(1 for x in transits if x["outlier"]),
        "outlier_max_ppm": max((x["depth_pred_ppm"] for x in transits if x["outlier"]), default=None),
        "shifted_segments": sum(1 for s in segments if s["shifted"]),
        "misaligned_share": (sum(s["transits"] for s in segments if s["shifted"]) / sum(s["transits"] for s in segments)
                             if segments else None),
    }


def timing(folder, single=None):
    """The timing of the bundle's predicted transits, with a summary (desk/src/recompute.js computeTiming)."""
    with open(os.path.join(folder, "candidate.json"), "r", encoding="utf-8") as f:
        cand = json.load(f)
    cols = load_lightcurve(os.path.join(folder, "lightcurve.csv"))
    lc = prepare(cols)
    period = _float(cand.get("period_days"))
    P = None if (bool(single) or not (period > 0)) else period
    dur = _float(cand.get("duration_hours")) / 24
    depth = _float(cand.get("depth_ppm"))
    out = timing_of(lc, _float(cand.get("epoch_btjd")), P, dur, depth / 1e6 if depth > 0 else None, segment_spans(cols),
                    timing_breaks(cols))
    out.update(timing_summary(out["transits"], dur * 24, out["segments"]))
    return out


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
    # values: the checked measurements. timing: context only (no answer field holds it).
    print(json.dumps({"measure_version": MEASURE_VERSION, "values": refs, "timing": timing(folder, single=single)},
                     indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
