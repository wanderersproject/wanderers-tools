"""ref-search 1.1: the reference transit search for P2 (ref-search 1, docs/research/SEARCH_HUNT_SCOPE.md section 2.3 and
docs/research/REF_SEARCH.md, with one change; ref_search.py, ref-search 1, stays frozen for P1).

The change (8 December 2026; P2_PREREG_DRAFT.md): every running mean on the 10-minute grid counts a window as
MIN_FILL full by the cells its points cover, not by the points in it. A point covers round(cadence / 10 min) cells,
at least 1, by its sector's cadence: 3 for 30-minute sectors, 1 for 10-minute and 200-second ones (whose points
are binned into the cells). The periodic SNR's transit count likewise counts in-transit bins times the cells they
cover. Before, 30-minute data filled a third of each window, so no window was ever valid there: no noise, no
periodic SNR and no single events (T0). Where every point covers 1 cell, ref-search 1's code runs unchanged, so its
records on 10-minute and 200-second data are byte-identical (test_ref_search_11.py).

One fix (9 December 2026, before P2's freeze): a periodic peak whose box holds no point counts as no peak (SNR 0), and
the next is taken (box_has_points). astropy's BLS can put a box's edge exactly on the data; compute_stats then found no
point in transit and raised, so the star had no record (one T1 injection). Only runs that raised change.

ref-search 1, as it was:

One module, used by our engine (search.py, the hunt test jobs) and later by volunteers' tools, so there is never a
second version. It needs only numpy and astropy. Every step is deterministic: the same files give the same answer.

  record, extras = run_star(read_files(paths), tic, rho_star=None, known=None)

Per star:
 1. read      TIME, PDCSAP_FLUX, PDCSAP_FLUX_ERR, SAP_FLUX, SAP_BKG, QUALITY, CROWDSAP and SECTOR. Keep cadences with
              no flag in QUALITY_BITMASK and a finite time and flux; drop a sector with fewer than MIN_POINTS.
 2. normalise each sector by its median. Known objects (P1) are masked here: +-(1.5 durations + 3 sigma_T).
 3. pulsations (critique B3): per sector, fit and subtract sinusoids faster than 2 c/d while the strongest
              Lomb-Scargle peak has a false-alarm probability below 1e-4 and its semi-amplitude is at least the 1-hour
              scatter once it is removed, at most 20. Sustained dips (1-h or 3-h means below 4 sigma and below the
              highest 0.5%), recomputed after each removal, are left out of the fit, so a transit train's harmonics
              are not taken for pulsations.
 4. bin       to 10-minute bins on a fixed absolute grid (floor(BTJD / 10 min)).
 5. detrend   (B5) a time-windowed Tukey biweight on the bins, per segment (split at gaps >= 0.5 d): 1.25 d for the
              periodic track, 3 d for the single track. Then clip upper outliers above 4 sigma (flares).
 6. periodic  (B1, B2, B4, B6) astropy box least squares over 0.5 d to min(40 d, baseline / 2), in period blocks.
              Each block searches only the durations the star's density allows (0.33x to 1.5x the circular-orbit
              duration, floor 0.4 h), and its log-spaced period grid drifts at most a third of its shortest duration
              over the baseline. The statistic is the red-noise SNR: depth x sqrt(transits) / sigma_D, where sigma_D
              is the scatter of the light curve binned to that duration and "transits" counts in-transit bins over
              bins per transit, so a partial transit counts in part. SDE is taken on that spectrum after removing a
              running median over period. Iterate: keep the top peak if SNR >= 7, SDE >= 7 and >= 2 transits have
              data, mask +-1.5 durations of it, search again; stop at the first peak below, or after 5 detections.
 7. single    box durations 1-24 h on the 3-d track; SNR = dip / that sector's scatter of the running mean at that
              duration; events overlapping a periodic detection's transits are skipped; the 5 strongest are kept.
 8. report    fixed fields: file hashes, n_points, rms_1h_ppm, n_prewhitened, bls_best and single_best (always
              filled), detections. No judgement and no pairing here. rms_1h_ppm, and the noise profile in the
              extras, are null where no window of that duration is MIN_FILL full (a star with very little data).

The thresholds are the starting values; test T2 sets the final ones. With thresholds lowered (a "floor"), the
iterative detection list is a prefix-extension of the list at any higher threshold, so one run serves every
threshold at or above the floor (hunt_tests.at_threshold).
"""
import hashlib
import platform
import sys

import numpy as np
from astropy.io import fits
from astropy.timeseries import BoxLeastSquares, LombScargle
from numpy.lib.stride_tricks import sliding_window_view

METHOD = "ref-search 1.1"
QUALITY_BITMASK = 17087          # lightkurve's "default" TESS bitmask (bits 1-6, 8, 10, 15), fixed here
MIN_POINTS = 200
SEG_GAP_D = 0.5                  # segments for detrending
EDGE_GAP_D = 0.1                 # gaps that count as edges for the single events' edge distance
BIN_D = 10.0 / 1440.0
# pulsations
PW_FMIN, PW_FMAX, PW_FAP, PW_MAX, PW_GUARD_SIGMA = 2.0, 72.0, 1e-4, 20, 4.0
PW_GUARD_BINS = (6, 18)          # 1-h and 3-h running means
# detrending
WIN_PERIODIC_D, WIN_SINGLE_D = 1.25, 3.0
BIWEIGHT_C, BIWEIGHT_ITER, BIWEIGHT_MIN_N = 5.0, 5, 10
CLIP_UPPER = 4.0
# periodic track
PMIN_D, PMAX_CAP_D = 0.5, 40.0
DURS_H = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 10.0)
DUR_LO, DUR_HI, DUR_FLOOR_H, DUR_NODENSITY_MIN_H = 0.33, 1.5, 0.4, 1.0
MAX_DUTY = 0.25                  # never a box longer than a quarter of the period
N_BLOCKS = 12
PHASE_DRIFT = 1.0 / 3.0
BLS_OVERSAMPLE = 10
SDE_TREND_CHUNK = 1000
SNR_MIN, SDE_MIN, MIN_TRANSITS, MAX_DETECTIONS = 7.0, 7.0, 2, 5
MASK_DURS = 1.5
MAX_SKIPS, DOMINATED_FRAC = 5, 0.8   # peaks resting on one transit: masked and passed over, at most 5 per star
# single track
SDURS_H = (1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 13.0, 16.0, 20.0, 24.0)
SINGLE_SNR_MIN, N_SINGLE, SINGLE_TOP_PER_DUR, MIN_FILL = 7.0, 5, 50, 0.67
# known objects (P1)
KNOWN_MASK_DURS, KNOWN_MASK_SIGMAS = 1.5, 3.0
RHO_SUN_LOGG = 4.438


# ----------------------------------------------------------------------------------------------------------- reading
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read_file(path):
    """One TESS light-curve file -> dict of arrays (float64) and header values. Raises on an unreadable file."""
    with fits.open(path, memmap=False) as h:
        d, h0, h1 = h[1].data, h[0].header, h[1].header

        def col(name):
            return np.array(d[name], dtype=np.float64) if name in d.columns.names else np.full(len(d), np.nan)
        out = {"path": path, "sha256": sha256_file(path), "sector": int(h0.get("SECTOR", -1)),
               "tic": int(h0.get("TICID", -1) or -1),
               "time": col("TIME"), "pdc": col("PDCSAP_FLUX"), "pdc_err": col("PDCSAP_FLUX_ERR"),
               "sap": col("SAP_FLUX"), "bkg": col("SAP_BKG"),
               "quality": np.array(d["QUALITY"], dtype=np.int64),
               "crowdsap": float(h1.get("CROWDSAP") or 1.0),
               "radius": h0.get("RADIUS"), "logg": h0.get("LOGG"), "teff": h0.get("TEFF")}
    return out


def read_files(paths):
    """-> (sectors, errors): sectors sorted by sector number; errors lists unreadable paths."""
    secs, errs = [], []
    for p in paths:
        try:
            secs.append(read_file(p))
        except Exception as e:  # noqa: BLE001 - any unreadable file is reported, never fatal
            errs.append((p, f"{type(e).__name__}"))
    secs.sort(key=lambda s: (s["sector"], s["sha256"]))
    return secs, errs


def rho_from_header(secs):
    """Stellar density (solar units) from the files' LOGG and RADIUS, or None."""
    for s in secs:
        try:
            g, r = float(s["logg"]), float(s["radius"])
        except (TypeError, ValueError):
            continue
        if np.isfinite(g) and np.isfinite(r) and r > 0:
            return float(10 ** (g - RHO_SUN_LOGG) / r)
    return None


# ------------------------------------------------------------------------------------------------------ preparation
def robust_sigma(x):
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return np.nan
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


def known_mask(t, known):
    """True where a cadence falls inside a known object's transit window: +-(1.5 durations + 3 sigma_T), with
    sigma_T = sqrt(t0_err^2 + (n period_err)^2) at epoch n. A known object without a period masks one event."""
    m = np.zeros(len(t), bool)
    for k in known or ():
        dur = float(k["duration_h"]) / 24.0
        t0, t0e = float(k["t0_btjd"]), float(k.get("t0_err_d") or 0.0)
        P, Pe = float(k.get("period_d") or 0.0), float(k.get("period_err_d") or 0.0)
        if P > 0:
            n = np.round((t - t0) / P)
            half = KNOWN_MASK_DURS * dur + KNOWN_MASK_SIGMAS * np.sqrt(t0e ** 2 + (n * Pe) ** 2)
            m |= np.abs(t - (t0 + n * P)) < half
        else:
            m |= np.abs(t - t0) < KNOWN_MASK_DURS * dur + KNOWN_MASK_SIGMAS * t0e
    return m


def _w(k, cover):
    """Per-bin cover for a running mean: None when every point covers 1 cell (ref-search 1's own code path)."""
    return None if cover == 1 else np.full(len(k), float(cover))


def low_guard(t, f, cover=1):
    """Cadences inside a sustained dip: the centred 1-h or 3-h running mean lies below both PW_GUARD_SIGMA times its
    own scatter and the deepest the light curve rises above 1 on that timescale (its 99.5th percentile), widened by
    half the window. A pulsation's troughs are as deep as its crests are high, so it is not flagged; a transit is."""
    k, _, fb = bin10(t, f)
    n = int(k[-1] - k[0]) + 1
    low = np.zeros(n, bool)
    for m in PW_GUARD_BINS:
        mean, valid = running_means(k, fb, m, _w(k, cover))
        if not valid.any():
            continue
        r = mean - 1.0
        thr = -max(PW_GUARD_SIGMA * robust_sigma(r[valid]), float(np.percentile(r[valid], 99.5)))
        hit = np.where(valid & (r < thr))[0]              # window j covers cells j..j+m-1; widen by m/2 each side
        mark = np.zeros(n + 1)
        np.add.at(mark, np.maximum(hit - m // 2, 0), 1)
        np.add.at(mark, np.minimum(hit + m + m // 2, n), -1)
        low |= np.cumsum(mark)[:n] > 0
    return low[np.floor(t / BIN_D).astype(np.int64) - k[0]]


def sigma_1h(t, f, cover=1):
    """The 1-hour scatter, measured as for rms_1h_ppm: the periodic track's biweight, then the 1-h running mean."""
    k, _, fb = bin10(t, f)
    flat = detrend(k, fb, WIN_PERIODIC_D)
    g = np.isfinite(flat)
    return sigma_binned(k[g], flat[g], 1 / 24.0, _w(k[g], cover)) if g.sum() > 10 else np.nan


def prewhiten(t, f, cover=1):
    """Subtract sinusoids faster than PW_FMIN c/d while the top Lomb-Scargle peak has FAP < PW_FAP. -> (f, freqs).
    Two guards keep a transit train's harmonics from being removed as pulsations (HUNT_REVIEW_1.md section 1.1):
     - the fit leaves out sustained dips (low_guard), recomputed on the residual after each removal, because on a
       pulsator the first guard is set by the pulsation's crests;
     - a sinusoid is removed only if its semi-amplitude is at least the 1-hour scatter of the light curve with that
       sinusoid taken out. A transit's harmonics stay below it; pulsations big enough to fake signals are above it.
       Weaker modes stay in, and the red-noise SNR counts them as noise."""
    r = f - 1.0
    cad = float(np.median(np.diff(t)))
    fmax = min(PW_FMAX, 0.45 / cad)
    freqs = []
    if fmax <= 1.5 * PW_FMIN:
        return f, freqs
    tt = t - t[0]
    for _ in range(PW_MAX):
        fit = ~low_guard(t, 1.0 + r, cover)
        if fit.sum() < MIN_POINTS:
            break
        ls = LombScargle(tt[fit], r[fit])
        fr, pw = ls.autopower(minimum_frequency=PW_FMIN, maximum_frequency=fmax, samples_per_peak=5)
        i = int(np.argmax(pw))
        fap = float(ls.false_alarm_probability(pw[i], minimum_frequency=PW_FMIN, maximum_frequency=fmax,
                                               method="baluev"))
        if not fap < PW_FAP:
            break
        step = float(fr[1] - fr[0])
        fine = np.linspace(fr[i] - step, fr[i] + step, 41)   # refine the peak, so one mode is removed once
        nu = float(fine[int(np.argmax(ls.power(fine)))])
        A = np.column_stack([np.sin(2 * np.pi * nu * tt), np.cos(2 * np.pi * nu * tt), np.ones_like(tt)])
        coef = np.linalg.lstsq(A[fit], r[fit], rcond=None)[0]
        model = A[:, :2] @ coef[:2]
        if not np.hypot(coef[0], coef[1]) >= sigma_1h(t, 1.0 + r - model, cover):
            break                                     # weaker than the hour-scale noise: not a pulsation to remove
        r = r - model
        freqs.append(nu)
    return 1.0 + r, freqs


def bin10(t, f):
    """Mean in fixed 10-minute bins: -> (bin index, mean time, mean flux)."""
    k = np.floor(t / BIN_D).astype(np.int64)
    uk, inv, cnt = np.unique(k, return_inverse=True, return_counts=True)
    return uk, np.bincount(inv, t) / cnt, np.bincount(inv, f) / cnt


def biweight_trend(y, half):
    """Tukey biweight location (c = 5, 5 iterations from the median) in a window of 2*half+1 bins, NaN-aware."""
    rows = np.isfinite(y)
    out = np.full(len(y), np.nan)
    if rows.sum() == 0:
        return out
    W = sliding_window_view(np.pad(y, half, constant_values=np.nan), 2 * half + 1)[rows]
    ok = np.isfinite(W)
    n = ok.sum(axis=1)
    M = np.nanmedian(W, axis=1)
    for _ in range(BIWEIGHT_ITER):
        d = W - M[:, None]
        mad = np.nanmedian(np.abs(d), axis=1)
        scale = np.where(mad > 0, BIWEIGHT_C * mad, np.inf)
        u = d / scale[:, None]
        w = np.where(ok & (np.abs(u) < 1), (1 - u ** 2) ** 2, 0.0)
        sw = w.sum(axis=1)
        step = np.where(sw > 0, np.nansum(np.where(ok, w * d, 0.0), axis=1) / np.where(sw > 0, sw, 1), 0.0)
        M = M + step
    M[n < BIWEIGHT_MIN_N] = np.nan
    out[rows] = M
    return out


def detrend(k, fb, window_d):
    """Biweight-detrend one sector's bins per segment (gaps >= SEG_GAP_D), then clip upper outliers. -> flat flux."""
    flat = np.full(len(fb), np.nan)
    cuts = np.where(np.diff(k) * BIN_D >= SEG_GAP_D)[0] + 1
    half = int(round(window_d / 2 / BIN_D))
    for seg in np.split(np.arange(len(k)), cuts):
        kk = k[seg] - k[seg][0]
        grid = np.full(int(kk[-1]) + 1, np.nan)
        grid[kk] = fb[seg]
        trend = biweight_trend(grid, half)[kk]
        flat[seg] = fb[seg] / trend
    r = flat - 1.0
    s = robust_sigma(r)
    flat[~(r <= CLIP_UPPER * s)] = np.nan          # also drops NaN trends
    return flat


def prepare_sector(s, known=None):
    """Steps 1-5 for one sector. -> None (too few points) or dict: n_points, freqs, k_all (every 10-minute bin with
    data before detrending) and per track (k, t, f, sector) of the bins kept after detrending and clipping."""
    t, f, q = s["time"], s["pdc"], s["quality"]
    ok = np.isfinite(t) & np.isfinite(f) & ((q & QUALITY_BITMASK) == 0)
    t, f = t[ok], f[ok]
    if len(t) < MIN_POINTS:
        return None
    o = np.argsort(t, kind="stable")
    t, f = t[o], f[o]
    f = f / np.median(f)
    m = known_mask(t, known)
    t, f = t[~m], f[~m]
    if len(t) < MIN_POINTS:
        return None
    cover = max(1, int(round(float(np.median(np.diff(t))) / BIN_D)))   # cells a point covers, by the cadence
    f, fr = prewhiten(t, f, cover)
    k, tb, fb = bin10(t, f)
    out = {"n_points": len(t), "freqs": fr, "k_all": k, "cover": cover}
    for name, win in (("p", WIN_PERIODIC_D), ("s", WIN_SINGLE_D)):
        flat = detrend(k, fb, win)
        g = np.isfinite(flat)
        out[name] = (k[g], tb[g], flat[g], np.full(g.sum(), s["sector"]))
    return out


def prepare(secs, known=None):
    """Sectors -> per-track arrays. Returns dict with n_points, n_prewhitened, freqs, sectors used, and for
    track in ('p', 's'): (k, t, f, sector) of the detrended 10-minute bins."""
    tracks = {"p": [], "s": []}
    n_points, freqs, used, cover = 0, [], [], {}
    for s in secs:
        ps = prepare_sector(s, known)
        if ps is None:
            continue
        cover[int(s["sector"])] = max(cover.get(int(s["sector"]), 1), ps["cover"])
        freqs += [(s["sector"], round(x, 5)) for x in ps["freqs"]]
        n_points += ps["n_points"]
        used.append(s["sector"])
        for name in ("p", "s"):
            tracks[name].append(ps[name])
    out = {"n_points": n_points, "n_prewhitened": len(freqs), "freqs": freqs, "sectors": used, "cover": cover}
    for name, parts in tracks.items():
        if parts:
            k, t, f, sec = (np.concatenate(x) for x in zip(*parts))
            o = np.argsort(k, kind="stable")
            out[name] = (k[o], t[o], f[o], sec[o])
        else:
            out[name] = None
    return out


# ------------------------------------------------------------------------------------------------- noise statistics
def running_means(k, f, m, w=None):
    """Running mean over m consecutive 10-minute grid cells (gaps count as empty). -> (start index into the grid,
    means, valid) on the full grid from k[0]. w: the cells each bin's point covers (1.1); a window is valid when the
    cells covered are MIN_FILL of it. None: every bin covers one cell (ref-search 1's code, unchanged)."""
    n = int(k[-1] - k[0]) + 1
    v = np.zeros(n)
    c = np.zeros(n)
    v[k - k[0]] = f
    c[k - k[0]] = 1.0
    cv = np.concatenate([[0.0], np.cumsum(v)])
    cc = np.concatenate([[0.0], np.cumsum(c)])
    if n < m:
        return np.zeros(0), np.zeros(0, bool)
    s = cv[m:] - cv[:-m]
    cnt = cc[m:] - cc[:-m]
    if w is None:
        valid = cnt >= MIN_FILL * m
    else:
        cw = np.zeros(n)
        cw[k - k[0]] = w
        ccw = np.concatenate([[0.0], np.cumsum(cw)])
        valid = (ccw[m:] - ccw[:-m]) >= MIN_FILL * m
    mean = np.where(cnt > 0, s / np.where(cnt > 0, cnt, 1), np.nan)
    return mean, valid


def sigma_binned(k, f, dur_d, w=None):
    """Red-noise scatter: robust sigma of the light curve's running mean over the duration."""
    m = max(int(round(dur_d / BIN_D)), 1)
    mean, valid = running_means(k, f, m, w)
    return robust_sigma(mean[valid]) if valid.any() else np.nan


def ppm(sigma):
    """A scatter in ppm, or None when it cannot be measured (NaN: no window of the duration is MIN_FILL full)."""
    return int(round(sigma * 1e6)) if np.isfinite(sigma) else None


# --------------------------------------------------------------------------------------------------- periodic track
def t14_circ_h(P, rho):
    """Circular-orbit central duration (h) for a star of density rho (solar units): 13 h (P/365 d)^(1/3) rho^(-1/3)."""
    return 13.0 * (np.asarray(P, float) / 365.0) ** (1 / 3) * rho ** (-1 / 3)


def durations_for(p1, p2, rho):
    """The durations (h) searched for periods p1..p2 (d)."""
    d = np.array(DURS_H)
    if rho is not None and rho > 0:
        lo = max(DUR_FLOOR_H, DUR_LO * float(t14_circ_h(p1, rho)))
        hi = DUR_HI * float(t14_circ_h(p2, rho))
        sel = d[(d >= lo) & (d <= hi)]
        if len(sel) == 0:                                  # keep the grid value nearest the allowed range
            sel = d[[int(np.argmin(np.where(d < lo, lo - d, d - hi)))]]
    else:
        sel = d[d >= DUR_NODENSITY_MIN_H]
    sel = sel[sel / 24.0 <= MAX_DUTY * p1]
    return sel if len(sel) else d[:1]


def period_blocks(base, rho, pmax):
    """[(periods, durations_h)] covering PMIN_D..pmax."""
    edges = np.exp(np.linspace(np.log(PMIN_D), np.log(pmax), N_BLOCKS + 1))
    out = []
    for i in range(N_BLOCKS):
        p1, p2 = edges[i], edges[i + 1]
        durs = durations_for(p1, p2, rho)
        dlnp = PHASE_DRIFT * (durs.min() / 24.0) / base
        last = i == N_BLOCKS - 1
        n = max(int(np.ceil(np.log(p2 / p1) / dlnp)), 2) + (1 if last else 0)
        out.append((np.exp(np.linspace(np.log(p1), np.log(p2), n, endpoint=last)), durs))
    return out


def sde_of(power):
    """SDE after removing a running median over period (medians of SDE_TREND_CHUNK-point chunks, interpolated)."""
    n = len(power)
    idx = np.arange(n)
    starts = np.arange(0, n, SDE_TREND_CHUNK)
    centres = np.array([idx[s:s + SDE_TREND_CHUNK].mean() for s in starts])
    meds = np.array([np.median(power[s:s + SDE_TREND_CHUNK]) for s in starts])
    trend = np.interp(idx, centres, meds) if len(starts) > 1 else np.full(n, meds[0])
    r = power - trend
    sd = np.std(r)
    return r, (float((r.max() - r.mean()) / sd) if np.isfinite(sd) and sd > 0 else 0.0)


def phase_dist(t, P, t0):
    return np.abs(((t - t0 + 0.5 * P) % P) - 0.5 * P)


def cover_of(sec, cover):
    """Per-bin cells covered, from each bin's sector and prepare()'s {sector: cover}; None when all are 1."""
    if not cover or all(v == 1 for v in cover.values()):
        return None
    return np.array([float(cover.get(int(x), 1)) for x in sec])


def box_has_points(t, P, D, T0):
    """Whether any point lies in the box, by astropy's own test in BoxLeastSquares.compute_stats (times as passed to
    it). astropy's power can put a box's edge exactly on the data, counting those points; compute_stats does not, and
    with no point in transit it raises. 9 December 2026: such a peak counts as no peak, so only runs that raised change."""
    hp = 0.5 * P
    return bool(np.any(np.abs((t - T0 + hp) % P - hp) < 0.5 * D))


def periodic_search(track, rho, snr_min=SNR_MIN, sde_min=SDE_MIN, max_det=MAX_DETECTIONS, cover=None):
    """-> (bls_best, detections, sequence). bls_best is the first iteration's top peak, whatever its strength.
    sequence lists every iteration's top peak in order as (kind, snr, sde), kind "det", "skip" (one transit, masked
    and passed over) or "stop", so a run at a low threshold can be replayed at any higher one (hunt_tests)."""
    k, t, f, sec_ = track
    w_all = cover_of(sec_, cover)
    base = float(t.max() - t.min())
    pmax = min(PMAX_CAP_D, base / 2)
    if pmax <= PMIN_D * 1.05 or len(t) < MIN_POINTS:
        return None, [], []
    blocks = period_blocks(base, rho, pmax)
    all_durs = np.unique(np.concatenate([b[1] for b in blocks]))
    mids = (all_durs[1:] + all_durs[:-1]) / 2
    keep = np.ones(len(t), bool)
    best0, dets, seq = None, [], []
    t_mid = float(np.median(t))
    skips = 0
    for it in range(max_det + MAX_SKIPS + 1):
        kk, tt, ff = k[keep], t[keep], f[keep]
        N = len(tt)
        if N < MIN_POINTS:
            break
        wk = None if w_all is None else w_all[keep]
        sig = np.array([sigma_binned(kk, ff, d / 24.0, wk) for d in all_durs])
        wbar = None if wk is None else float(np.mean(wk))     # cells an in-transit bin covers, on average
        bls = BoxLeastSquares(tt, ff - 1.0, dy=np.ones(N))
        P_, S_, D_, T_, dep_, J_ = [], [], [], [], [], []
        for periods, durs in blocks:
            r = bls.power(periods, durs / 24.0, objective="likelihood", oversample=BLS_OVERSAMPLE)
            a = np.asarray(r.depth_err, float) ** 2
            disc = np.maximum(N * N - 4.0 * N / np.where(a > 0, a, np.inf), 0.0)
            n_in = (N - np.sqrt(disc)) / 2.0                 # in-transit bins (dy = 1: depth_err^2 = 1/n_in + 1/n_out)
            dur = np.asarray(r.duration, float)
            n_tr = n_in * BIN_D / dur if wbar is None else n_in * wbar * BIN_D / dur
            j = np.searchsorted(mids, dur * 24.0)            # astropy rounds boxes to its bins: use the nearest grid value
            s_d = sig[j]
            depth = np.asarray(r.depth, float)
            # astropy leaves an empty entry (duration 0, a leftover depth) at a period where it fits no box: no peak
            ok = (depth > 0) & (dur > 0) & np.isfinite(n_tr) & np.isfinite(s_d) & (s_d > 0)
            snr = np.where(ok, depth * np.sqrt(np.where(ok, n_tr, 0.0)) / np.where(ok, s_d, 1.0), 0.0)
            P_.append(periods)
            S_.append(snr)
            D_.append(dur)
            J_.append(j)
            T_.append(np.asarray(r.transit_time, float))
            dep_.append(depth)
        P_, S_, D_, T_, dep_, J_ = (np.concatenate(x) for x in (P_, S_, D_, T_, dep_, J_))
        S_ = np.nan_to_num(S_, nan=0.0)
        i = int(np.argmax(S_))
        while S_[i] > 0 and not box_has_points(tt, P_[i], D_[i], T_[i]):
            S_[i] = 0.0                                      # no point in its box: no peak (9 December 2026)
            i = int(np.argmax(S_))
        _, sde = sde_of(S_)
        P, D, T0 = float(P_[i]), float(D_[i]), float(T_[i])
        if box_has_points(tt, P, D, T0):
            st = bls.compute_stats(P, D, T0)
            n_data = int(np.sum(np.asarray(st["per_transit_count"]) > 0))
            ll = np.nan_to_num(np.asarray(st["per_transit_log_likelihood"], float), nan=0.0)
            pos = ll[ll > 0]
            dominated = bool(pos.size and pos.max() > DOMINATED_FRAC * pos.sum())
        else:
            n_data, dominated = 0, False                     # every SNR is 0 and its box is empty: a stop
        T0 = float(T0 + np.round((t_mid - T0) / P) * P)      # the transit nearest the middle of the data
        cand = {"period_d": round(P, 6), "t0": round(T0, 4), "duration_h": float(all_durs[J_[i]]),
                "depth_ppm": int(round(dep_[i] * 1e6)), "snr": round(float(S_[i]), 2), "sde": round(sde, 2),
                "n_transits": n_data}
        if it == 0:
            best0 = dict(cand)
        one = n_data < MIN_TRANSITS or dominated
        kind = "stop" if not cand["snr"] >= snr_min else ("skip" if one else
                                                          ("stop" if not cand["sde"] >= sde_min else "det"))
        seq.append((kind, cand["snr"], cand["sde"]))
        if kind == "stop":
            break
        if kind == "det":
            dets.append(dict(type="periodic", **cand, rank=len(dets) + 1))
            keep &= phase_dist(t, P, T0) >= MASK_DURS * D
            if len(dets) >= max_det:
                break
        else:
            # A strong peak resting on one transit is a single event (the single track reports it), not a reason to
            # stop: mask that transit and search on, at most MAX_SKIPS times. Its SDE does not matter.
            skips += 1
            if skips > MAX_SKIPS:
                seq[-1] = ("stop", cand["snr"], cand["sde"])
                break
            tc = float(np.asarray(st["transit_times"], float)[int(np.argmax(ll))])
            keep &= np.abs(t - tc) >= MASK_DURS * D
    return best0, dets, seq


# ----------------------------------------------------------------------------------------------------- single track
def edges_of(t):
    gaps = np.where(np.diff(t) > EDGE_GAP_D)[0]
    return np.concatenate([[t[0], t[-1]], t[gaps], t[gaps + 1]])


def single_search(track, periodic_dets, snr_min=SINGLE_SNR_MIN, cover=None):
    """-> (single_best, single detections). Events are box dips on the 3-d track, SNR against the event's own
    sector's scatter at that duration."""
    k, t, f, sec = track
    edges = edges_of(t)                                   # data edges, before the periodic transits are cut out
    keep = np.ones(len(t), bool)
    for d in periodic_dets:                               # the periodic detections' transits are not single events
        keep &= phase_dist(t, d["period_d"], d["t0"]) >= MASK_DURS * d["duration_h"] / 24.0
    k, t, f, sec = k[keep], t[keep], f[keep], sec[keep]
    if len(t) < MIN_POINTS:
        return None, []
    w = cover_of(sec, cover)
    n = int(k[-1] - k[0]) + 1
    gsec = np.full(n, -1)
    gsec[k - k[0]] = sec
    cands = []
    for dh in SDURS_H:
        m = max(int(round(dh / 24.0 / BIN_D)), 2)
        mean, valid = running_means(k, f, m, w)
        if len(mean) == 0:
            continue
        dip = 1.0 - mean
        centre_idx = np.arange(len(mean)) + m // 2
        wsec = gsec[np.minimum(centre_idx, n - 1)]
        snr = np.zeros(len(mean))
        for s in np.unique(wsec[valid & (wsec >= 0)]):
            sel = valid & (wsec == s)
            if sel.sum() < 10:
                continue
            sd = robust_sigma(dip[sel])
            if sd > 0:
                snr[sel] = dip[sel] / sd
        order = np.lexsort((np.arange(len(snr)), -snr))[:SINGLE_TOP_PER_DUR]
        for j in order:
            if snr[j] <= 0:
                break
            tc = (k[0] + j + m / 2.0) * BIN_D
            cands.append((float(snr[j]), float(tc), dh, float(dip[j])))
    cands.sort(key=lambda c: (-c[0], c[1], c[2]))
    events = []
    for c in cands:
        if any(phase_dist(np.array([c[1]]), d["period_d"], d["t0"])[0] < 0.5 * (d["duration_h"] + c[2]) / 24.0
               for d in periodic_dets):
            continue
        if all(abs(c[1] - e[1]) > max(c[2] / 24.0, e[2] / 24.0, 0.25) for e in events):
            events.append(c)
        if len(events) >= N_SINGLE:
            break
    if not events:
        return None, []
    fmt = [{"t0": round(e[1], 4), "duration_h": e[2], "depth_ppm": int(round(e[3] * 1e6)), "snr": round(e[0], 2),
            "edge_dist_d": round(float(np.min(np.abs(edges - e[1]))), 3)} for e in events]
    best = {k_: fmt[0][k_] for k_ in ("t0", "duration_h", "snr")}
    dets = [dict(type="single", **e, rank=i + 1) for i, e in enumerate([x for x in fmt if x["snr"] >= snr_min])]
    return best, dets


def coverage(k, merge=3):
    """Runs of 10-minute bins with data, [first k, last k], merging breaks of up to `merge` empty bins."""
    if len(k) == 0:
        return []
    cut = np.where(np.diff(k) > merge + 1)[0]
    starts = np.concatenate([[0], cut + 1])
    ends = np.concatenate([cut, [len(k) - 1]])
    return [[int(k[a]), int(k[b])] for a, b in zip(starts, ends)]


# --------------------------------------------------------------------------------------------------------- the star
def env():
    import astropy
    return {"python": platform.python_version(), "numpy": np.__version__, "astropy": astropy.__version__,
            "os": sys.platform}


def run_star(secs, tic, rho_star=None, known=None, snr_min=SNR_MIN, sde_min=SDE_MIN, single_snr_min=SINGLE_SNR_MIN,
             read_errors=()):
    """secs from read_files (possibly transformed by a test job). -> (record, extras).

    record is the fixed answer for one star (SEARCH_HUNT_SCOPE.md section 2.4). extras holds what our own tests need
    and volunteers never report: the noise profile per duration, the removed frequencies and the density used."""
    rec = {"tic": int(tic), "status": "ok", "files": [{"sector": s["sector"], "sha256": s["sha256"]} for s in secs]}
    extras = {}
    if not secs:
        rec["status"] = "error" if read_errors else "no_data"
        if read_errors:
            rec["reason"] = "unreadable"
        return rec, extras
    rho = rho_star if rho_star is not None else rho_from_header(secs)
    prep = prepare(secs, known)
    if prep["p"] is None or prep["s"] is None:
        rec.update(status="error", reason="too_few_points")
        return rec, extras
    kp, tp, fp, sp = prep["p"]
    wp = cover_of(sp, prep["cover"])
    bls_best, pdets, seq = periodic_search(prep["p"], rho, snr_min, sde_min, cover=prep["cover"])
    single_best, sdets = single_search(prep["s"], pdets, single_snr_min, cover=prep["cover"])
    rec.update(n_points=prep["n_points"], rms_1h_ppm=ppm(sigma_binned(kp, fp, 1 / 24.0, wp)),
               n_prewhitened=prep["n_prewhitened"],
               bls_best=None if bls_best is None else {x: bls_best[x] for x in
                                                       ("period_d", "t0", "duration_h", "snr", "sde")},
               single_best=single_best, detections=pdets + sdets)
    extras = {"rho_star": None if rho is None else round(float(rho), 4),
              "noise_ppm": {str(d): ppm(sigma_binned(kp, fp, d / 24.0, wp)) for d in DURS_H + SDURS_H[5:]},
              "freqs": prep["freqs"], "sectors_used": prep["sectors"], "bls_best_depth_ppm":
              None if bls_best is None else bls_best["depth_ppm"],
              "baseline_d": round(float(tp.max() - tp.min()), 3), "sequence": seq, "coverage": coverage(kp),
              "bins": int(len(tp))}
    return rec, extras


def search_files(paths, tic, **kw):
    """Convenience: read and search. Volunteers' tools call this; the answer is {"method", "env", "stars": [...]}."""
    secs, errs = read_files(paths)
    return run_star(secs, tic, read_errors=errs, **kw)
