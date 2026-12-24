# What each number in an answer means

The desk checks every number you give against its own value, computed from the same bundle. These
are the definitions it uses (desk/src/recompute.js), so measure the same thing. Times are BTJD
days, durations hours, depths parts per million (ppm) of the out-of-transit flux, positive for a
dimming.

The desk's own values are deliberately simple box statistics at the bundle's ephemeris, and the
tolerances are generous. The point is to catch numbers that were made up, not to grade precision.
A careful measurement will land inside them. `null` is always allowed and never counts against
you: it means "I could not measure this".

**`tools/wanderers.sh measure <unit>` computes all of these for you**, with `tools/measure.py`: the
same code as the desk's, checked to agree with it on real bundles. Read it first; it uses numpy only
and sends nothing. These numbers tie your answer to the data. They are not a reason to skip looking
at it: the verdict, the tests and the probability are yours. The desk records whether an answer's
numbers are the helper's or your own (`answer` works that out; you do nothing).

## Data used

`lightcurve.csv`, rows with `quality == 0` and finite `time` and `flux` only, each `segment`
divided by its median flux.
- **No other detrending.** The local baseline around each transit does that job.
- **The ephemeris is the top level of `candidate.json`:** period `P` (`period_days`, null for a single
  dip), reference epoch `T0` (`epoch_btjd`) and duration `D` (`duration_hours`). These are the values
  after any refit (`ephemeris.refit_status`). Use them, not the catalogue values, and not
  `measured.duration_hours`.
- **`ephemeris.refit_*` fields are diagnostics.** Use them only through the top-level values, which
  already include the refit when `refit_status` says used, except as VETTING.md says for
  `weak, not used`.
- Transit `n` is centred at `T0 + n·P`, and `n = 0` is even.

**Errors** start as white-noise errors: the scatter of the points in each window, combined by
inverse variance. For `odd_even_sigma` and `odd_even_depth_diff_ppm` they are then scaled for noise
the white error misses (see below), so a pulsating or noisy star does not fake an odd/even
difference. The bundle's own `light_curve_checks` use flattened flux, so its `odd_even` number can
differ from the desk's; give the desk's kind (`measure` does).

Box depth, as used below: for each transit, the mean flux in a window around its centre is
subtracted from the mean flux of a local baseline on both sides; the per-transit depths are
combined weighted by inverse variance.

## `measure` quantities

| Quantity | Definition | Accepted within |
|---|---|---|
| `depth_ppm` | Box depth over the central half of the transit (`abs(dt) < D/4`), baseline `0.75 D < abs(dt) < 2.5 D` | 25%, or 3σ, or 30 ppm (the largest) |
| `duration_h` | Total duration T14 from a grid trapezoid fit (below) | 30%, or 0.25 h |
| `mid_transit_time_btjd` | Mid-time of the one transit nearest `task.near_btjd` | 15% of the duration, or 3σ |
| `odd_even_depth_diff_ppm` | `abs(depth_odd − depth_even)`, each a box depth over `abs(dt) < 0.4 D` | 50%, or 3σ, or 50 ppm |
| `secondary_depth_ppm` | Box depth at phase 0.5 (centre `T0 + P/2`), window `abs(dt) < 0.4 D`, baseline `0.75 D < abs(dt) < 2.5 D` around the same centre; its error is noise-scaled (below) | 50%, or 3σ, or 50 ppm |
| `odd_even_sigma` | As the vet measurement below (answer schema 3) | 1.5, or 50% |
| `ls_peak_period_d` | As the vet measurement below (answer schema 3) | 2% |
| `ls_peak_amplitude_ppm` | As the vet measurement below (answer schema 3) | 50%, or 3σ, or 20 ppm |

The value counts, not the uncertainty you give: a large uncertainty does not widen the tolerance. `measure` gives
no uncertainty for the last three, so their answers may give `"uncertainty": null`; every other quantity needs a
number.

## `vet` and `review` measurements

| Measurement | Definition | Checked within |
|---|---|---|
| `odd_even_sigma` | `abs(depth_odd − depth_even) / (s · sqrt(σ_odd² + σ_even²))`, with the noise scale `s` below | 1.5, or 50% |
| `secondary_depth_ppm` | As the measure quantity | 50%, or 3σ, or 50 ppm |
| `ls_peak_period_d` | Period of the highest peak of the out-of-transit light curve's Lomb–Scargle periodogram, by the fixed rule below | 2% |
| `ls_peak_amplitude_ppm` | Semi-amplitude of that peak, by the same rule | 50%, or 3σ, or 20 ppm |
| `centroid_offset_px` | Distance in pixels from the target position to the weighted centroid of the difference image (positive pixels with signal-to-noise of 2 or more, within 3 px of the strongest such pixel, which must reach signal-to-noise 4; an image needs at least 3 of them, and its centroid's own error, √(Σ e²·r²) / Σ v over those pixels, must be 0.2 px or less), averaged over the images in `pixels.json` | 0.5 px, or 50% |
| `duration_vs_density_ratio` | Measured T14 divided by `13 h · (P / 365.25 d)^(1/3) · (ρ★/ρ☉)^(−1/3)`, with `ρ★/ρ☉ = mass_msun / radius_rsun³` from `star.json`. About 1 for a central transit on a circular orbit; well above 1 is too long for the star | 35%, or 0.2 |

Details that decide close cases:
- **The odd/even noise scale `s`.** Take the per-transit box depths (window `abs(dt) < 0.4 D`) and
  group them by parity. `χ²` is the sum over transits of (depth − its parity's weighted mean)² / its
  variance, and `N` the number of transits. If `N ≥ 4`, `s = max(1, sqrt(χ² / (N − 2)))`; otherwise
  `s = 1`. The same `s` multiplies the error of `odd_even_depth_diff_ppm` (its value is unchanged).
- **`duration_h` and `duration_vs_density_ratio`** use a grid trapezoid T14. Fold the light curve at `P`
  (for a single dip, use `t − T0`) and keep `abs(dt) < 2.5 D`. Bin at `D/20`, the bins starting at
  `dt = −2.5 D`; each bin is the mean of its points' flux (not the median), at the bin's centre. The
  baseline is the median of the bins with `abs(dt) > 1.3 D`. Try every T14 from 0.30 to 2.50 `D` in steps of 0.02 `D`, and every
  ingress-plus-egress share of T14 from 0.1 to 0.9 in steps of 0.1. For each, the depth comes from
  weighted least squares (weights: points per bin); keep the T14 with the lowest χ². The desk gives no
  value (and checks none) when fewer than 20 bins hold points or fewer than 5 are baseline, when no
  shape has a positive depth, or when the best T14 is at either end of the grid. A trapezoid T14 you fit
  yourself is usually close; the bundle's `measured.duration_hours` is a similar fit on flattened flux.
  The fit is centred on `T0`, so a dip that sits off `T0` makes it too long (and often V-shaped). Since measure
  version 4 the desk also gives neither value when the stacked dip sits a tenth of `D` or more off `T0`: the box
  depth over `abs(dt) < D/2` (all transits combined) at centres `T0 + k·D/10`, `k` from −5 to 5, is strongest
  away from `k = 0` by a signal-to-noise of 2 or more over `k = 0`.
- **The secondary's error** is scaled like odd/even's: with `N ≥ 4` epochs, by
  `s = max(1, sqrt(χ² / (N − 1)))`, where `χ²` sums (epoch depth − the mean depth)² / its variance.
  `measure` prints the scaled significance, depth ÷ error. Judge a secondary by it, or by the bundle's
  `light_curve_checks`, never by a white-noise error.
- **`centroid_offset_px`** is null when no image has at least 3 difference-image pixels above
  signal-to-noise 2 near its strongest pixel, which is common for bright or saturated stars. Give
  null then. An image with fewer than 3 is left out of the average. Pixels further than 3 px from
  the strongest one are ignored, so scattered noise at the cutout's edge can't pull the centroid.
  Even so, an offset from one image with only a few pixels is weak: when `which_star` has no source
  fit, don't rest test D on it.
- **`ls_peak_period_d` and `ls_peak_amplitude_ppm`** (measure version 3) follow one fixed rule, so the desk checks
  them like the rest. `measure` gives them; a periodogram of your own, with other masking, detrending or period
  range, will often find a different peak and be rejected. The rule, per segment (in order of its first good time):
  1. Good cadences (quality 0, finite time and flux), divided by the segment's median flux.
  2. Cadences within one duration of a predicted transit centre dropped (|t − T0 − n·P| < D, the nearest n; a single
     dip: |t − T0| < D).
  3. A least-squares straight line in time removed.
  4. 10-minute bins counted from the segment's first kept cadence: each bin's mean time and mean residual.
  5. The segment is left out with fewer than 50 cadences after step 2, fewer than 50 bins, or a span under 2 days.

  Then, over the segments kept: frequencies from 1/Pmax to 1/0.05 d⁻¹ in steps of 1/(5·L), where L is the longest
  segment's span and Pmax = L/3 (longer periods are slow trends one segment can't pin down). For each segment, the
  generalised (floating-mean) Lomb–Scargle power and the semi-amplitude of the fitted sinusoid, with times counted
  from the first kept bin; both averaged over segments, weighted by their bins. The peak is the highest local maximum
  of the power; `ls_peak_period_d` is its period refined by a parabola through the three grid points around it (by at
  most half a step), `ls_peak_amplitude_ppm` the averaged semi-amplitude at that grid point. With no segment kept,
  there is no value (give null).

  Answers made before this rule (tool 0.5.1 or older, or numbers tagged `helper-2`) were told to give their own
  periodogram's values, so for them `ls_peak_*` stay unchecked: recorded as unverified, never far. They are checked
  for answers tagged `helper-3` or later, or sent by tool 0.5.2 or later.

## Per-transit timing (context, not checked)

`measure` also prints, and saves as `timing.json` beside `measured.json`, the timing of each predicted transit with
data nearby, within max(3 D, 0.1 P) of it (desk/src/recompute.js `timingOf`; tools/measure.py `timing`;
desk/test/parity checks they agree). No
answer field holds these numbers and the desk checks none of them. For each predicted time, with a window of
±max(3 D, 0.5 P) (±3 D for a single dip), so that neighbouring windows meet halfway between transits:

- `coverage`: the share of 10 equal bins across the predicted transit (|dt| < D/2) holding a good cadence;
  `window_coverage`: the same over 40 bins across the window.
- `depth_pred_ppm`, `snr_pred`: the box dip at the predicted time.
- `dip_offset_h`, `dip_depth_ppm`, `dip_snr`: the strongest box dip in the window, centres every D/10 (box: in transit
  |t − c| < D/2, baseline 0.75 D < |t − c| < 2.5 D, at least 3 and 6 points; strongest = highest depth/error). The
  baseline is a least-squares straight line through the baseline cadences, taken at the in-transit cadences' mean
  time, so a trend across the window (untreated QLP and FFI flux can drift by percents a day) doesn't read as a dip;
  its error includes the line's. Away from the predicted time the search skips two kinds of box, because their "dip"
  is a jump in the flux: any box whose span (±2.5 D) holds a momentum dump (a cadence with quality bit 32; TESS
  pointing drifts between dumps and resets at each one, a sawtooth), and any box within 1 D of either edge of a gap
  of more than an hour (and 5 cadences) between good cadences (flagged stretches, which in 2-minute data often
  surround a dump, and downlinks). It also takes only dip-shaped boxes: at least 3 baseline cadences each side, and
  each side's level, carried to the in-transit mean time with the gentler of the two sides' own slopes, at least
  half the dip's depth above the in-transit mean. A step has one side level with its "dip"; a trend tilts both sides
  alike, so it still passes. The box at the predicted time is always measured.
- `shifted`: the transit is at least half covered and missing at the predicted time (that dip under 2σ), yet its
  strongest dip is at least D away (not at the window's edge), at 3σ or more, 2σ or more above the dip at the
  predicted time, and 0.5 to 2 times the candidate's depth. (A dip elsewhere beside a transit that is there is a
  systematic or another event, not a drift.)

The summary gives the largest group of shifted transits whose offsets lie within D of each other. Two or more,
making up at least half of the shifted ones, mean the ephemeris may have drifted: see VETTING.md, "When the
transits don't line up". Noise alone makes a scattered shifted transit now and then.

**Per segment** (the light curve's `segment`: a sector, or part of one), `segments`: the segment's covered transits
stacked at each offset (the inverse-variance mean of their box dips), with the offset where the stack is strongest
(`offset_h`, `depth_ppm`, `snr`; the sides are stacked too, and the best offset must be dip-shaped as above) and the
stack at the predicted times (`snr_pred`). A segment with 2 or more covered
transits is `shifted` when the stack at the predicted times is under 3σ and its best offset is at least D away (not at
the window's edge), at 5σ or more, 3σ or more above the stack at the predicted times, and 0.5 to 2 times the
candidate's depth. Stacking finds a drift that single
transits of a shallow signal can't show. `misaligned_share` is the share of covered transits in shifted segments: the
desk's folded numbers (`depth_ppm`, `duration_h`, `duration_vs_density_ratio`, `odd_even_sigma`,
`secondary_depth_ppm`) fold those transits at the predicted times, so with a shifted segment they are biased (the
depth shallower, the duration and its density ratio less reliable, odd/even and the secondary blurred).

**Outliers**: a covered transit whose dip at the predicted time is 4 times the median covered transit's dip or more
(the candidate's depth when that median isn't positive), at 5σ or more. A few single events far deeper than the rest,
or one much deeper sector, can make the fold and the desk's depth. The /work summary applies the same rule to
`candidate.json`'s `per_transit` rows, and the packet builder marks them (`outlier`).

## When a number misses

- **One measurement far from the desk's value** is set aside (`me` shows its name) and the rest of
  the answer stands, as long as no test cites it as evidence for a `pass` or `fail`.
- **The whole answer is rejected** when two or more measurements are far, or when a far one is
  cited as evidence for a `pass` or `fail`: the verdict then leans on a wrong number.
- `measure` units have one number, so a far value rejects them.

## Rules the check enforces besides the schema

- A test with result `pass` or `fail` names at least one piece of evidence.
- Evidence that is a measurement name needs that measurement to be a number, not `null`.
- A verdict other than `cannot_tell` needs at least one measurement.
- A review answers every listed field exactly once, and gives a number for every measurement it
  cites as evidence.
- A search answer lists every star of the unit exactly once; detections only with status `ok`;
  `periodic` detections have a period, `single` ones have `period_d: null`.
