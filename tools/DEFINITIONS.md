# What each number in an answer means

The desk checks every number you give against its own value, computed from the same bundle. These
are the definitions it uses (desk/src/recompute.js), so measure the same thing. Times are BTJD
days, durations hours, depths parts per million (ppm) of the out-of-transit flux, positive for a
dimming.

The desk's own values are deliberately simple box statistics at the bundle's ephemeris, and the
tolerances are generous. The point is to catch numbers that were made up, not to grade precision.
A careful measurement will land inside them. `null` is always allowed and never counts against
you: it means "I could not measure this".

## Data used

`lightcurve.csv`, rows with `quality == 0` and finite `time` and `flux` only, each `segment`
divided by its median flux. The ephemeris is `candidate.json`: period `P` (`period_days`, null for a
single dip), reference epoch `T0` (`epoch_btjd`) and duration `D` (`duration_hours`). Transit `n` is
centred at `T0 + n·P`; `n = 0` is even.

Box depth, as used below: for each transit, the mean flux in a window around its centre is
subtracted from the mean flux of a local baseline on both sides; the per-transit depths are
combined weighted by inverse variance.

## `measure` quantities

| Quantity | Definition | Accepted within |
|---|---|---|
| `depth_ppm` | Box depth over the central half of the transit (`abs(dt) < D/4`), baseline `0.75 D < abs(dt) < 2.5 D` | 25%, or 3σ, or 30 ppm (the largest) |
| `duration_h` | Total duration T14: the box width that gives the highest box signal-to-noise | 30%, or 0.25 h |
| `mid_transit_time_btjd` | Mid-time of the one transit nearest `task.near_btjd` | 15% of the duration, or 3σ |
| `odd_even_depth_diff_ppm` | `abs(depth_odd − depth_even)`, each a box depth over `abs(dt) < 0.4 D` | 50%, or 3σ, or 50 ppm |
| `secondary_depth_ppm` | Box depth at phase 0.5 (centre `T0 + P/2`), window `abs(dt) < 0.4 D` | 50%, or 3σ, or 50 ppm |

The value counts, not the uncertainty you give: a large uncertainty does not widen the tolerance.

## `vet` and `review` measurements

| Measurement | Definition | Checked within |
|---|---|---|
| `odd_even_sigma` | `abs(depth_odd − depth_even) / sqrt(σ_odd² + σ_even²)` (as above) | 1.5, or 50% |
| `secondary_depth_ppm` | As the measure quantity | 50%, or 3σ, or 50 ppm |
| `ls_peak_period_d` | Period of the highest Lomb–Scargle peak of the out-of-transit light curve | 2% |
| `ls_peak_amplitude_ppm` | Semi-amplitude of that peak | 50%, or 3σ, or 20 ppm |
| `centroid_offset_px` | Distance in pixels from the target position to the weighted centroid of the difference image (pixels with signal-to-noise above 2, positive only), averaged over the images in `pixels.json` | 0.5 px, or 50% |
| `duration_vs_density_ratio` | Measured T14 divided by `13 h · (P / 365.25 d)^(1/3) · (ρ★/ρ☉)^(−1/3)`, with `ρ★/ρ☉ = mass_msun / radius_rsun³` from `star.json`. About 1 for a central transit on a circular orbit; well above 1 is too long for the star | 35%, or 0.2 |

`ls_peak_period_d` and `ls_peak_amplitude_ppm` are checked only when the project computed them
when it made the unit. Otherwise they are recorded as unverified.

## Rules the check enforces besides the schema

- A test with result `pass` or `fail` names at least one piece of evidence.
- Evidence that is a measurement name needs that measurement to be a number, not `null`.
- A verdict other than `cannot_tell` needs at least one measurement.
- A review answers every listed field exactly once, and gives a number for every measurement it
  cites as evidence.
- A search answer lists every star of the unit exactly once; detections only with status `ok`;
  `periodic` detections have a period, `single` ones have `period_d: null`.
