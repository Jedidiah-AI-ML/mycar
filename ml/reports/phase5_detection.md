# Phase 5 steps 2–3: detection and the evaluation report (the PRD exit gate)

Notebook: `ml/notebooks/04_detection_eval.ipynb`, built by `_build_04_detection_eval.py`.
First run 2026-11-25; **re-run 2026-12-04 with Mode 06 (step 3)**, and every number below is
from that run. Code:
- `ml/health/detect.py`: the detector, 10 unit tests;
- `ml/health/evaluate.py`: scoring, 3 tests;
- `ml/health/eval_set.py`: the simulated evaluation set;
- `ml/health/mode06.py`: Mode 06 margins, using the same table as the backend.

The numbers are in `phase5_detection.yaml`; all settings are `SEED - validate`.

## Gate: 2 of 3, with the lead-time gap accepted by Wisdom (2026-12-04)

**Wisdom's decisions (2026-12-04):**
1. **Accepted the lead-time gap:** the 500 km target can't be met with the simulator's fault timings. Real lead time gets re-measured in the Phase 9 field test.
2. **Adopted the stricter Service-soon rule** (`z_ss` 9, `ewma_ss` 6). It's applied after tuning, and it changes no Watch-level result.

| PRD 5 target | Result (held-out cars only) | |
|---|---|---|
| Detect ≥ 70 % of injected gradual faults | **100 %**: all 9 library faults × 5 profiles, each raised by an indicator that can see that fault | PASS |
| Median lead ≥ 500 km before the **pending** code | **444 km** over 40 detected faults that set a code | **FAIL** (accepted gap) |
| ≤ 0.5 false "Service soon" per 1,000 km on clean drives | **0.00** over 27,868 km (10 clean cars × 90 days) | PASS |

### Why the lead-time target can't be met here

Lead time can't be longer than the gap between a fault **starting** and its code going
**pending**. In the simulator's fault library that gap is often short:

| Fault | Window: start → pending (median km) | Our lead (median km) | Share of the window |
|---|---|---|---|
| Stuck-open thermostat | 75 | 65 | 86 % |
| Vacuum leak | 333 | 289 | 87 % |
| Misfire | 453 | 429 | 95 % |
| Ageing O2 sensor | 464 | 313 | 67 % |
| Failing alternator | 481 | 419 | 87 % |
| Dirty MAF | 820 | 721 | 88 % |
| Low coolant | 831 | 491 | 59 % |
| Catalyst | 897 | 639 | 71 % |
| Weak battery | (sets no code) | caught days after it starts | — |

A perfect detector, alerting the moment each fault began, would score a median of **500 km**.
We score 444 km, using **85 % of the available window**. The fault timings are SEED P3 (plausible
shapes, not measured). Real faults that degrade more slowly would leave a longer window,
which the detector mostly turns into lead time.

## What Mode 06 (step 3) changed

| Held-out | Before Mode 06 (7 faults) | With Mode 06 (all 9) |
|---|---|---|
| Detected (Watch) | 100 % | 100 % |
| Median lead before pending | 375 km | 444 km |
| False Watch per 1,000 km | 2.5 | **1.2** |
| False Service soon per 1,000 km | 0.00 | 0.00 |
| O2 sensor / catalyst detected | 80 % / 40 % (fuel trims only) | **100 % / 100 %** |
| Misfire reaching Service soon | 0 % | **100 %** |

The ECU's own self-tests raise the alert first for 3 of 5 catalysts, 2 of 5 O2 sensors and
3 of 5 misfires. Fuel trims raise the rest. Mode 06 margins are steady on a healthy car,
so tuning could pick a slightly more sensitive Watch setting within the false-alarm limit.

## The detector

Per car, per indicator:
- a burn-in baseline blended with the engine family's prior;
- a robust z-score (median and MAD);
- EWMA and CUSUM for slow drifts;
- hysteresis: 2 of 3 trips to raise, 5 healthy trips to clear.

Burn-in can't raise above Watch. Values are learnt only while healthy, so a fault isn't
absorbed into the baseline. While an anomaly is open, CUSUM is held at zero; it finds a
drift, it doesn't judge whether one persists.

**Settings** (tuned on the tuning cars only; the Service-soon pair is Wisdom's decision):

| Setting | Value |
|---|---|
| `z_watch` / `z_ss` | 3.0 / **9.0** (decision; the tuned default is 7.0) |
| CUSUM allowance / Watch limit / Service-soon limit | 0.5 / 8 / 25 |
| EWMA λ / Watch / Service soon | 0.2 / 2.0 / **6.0** (decision; default 4.5) |
| Burn-in | 10 values or 14 days |
| Baseline window | 60 |

## Against the trivial baseline, and the Isolation Forest

| Held-out | Detection | Median lead (pending) | False Watch / 1,000 km |
|---|---|---|---|
| **Detector** | 100 % | 444 km | **1.2** |
| Trivial (fixed population threshold, no baseline) | 100 % | 446 km | 9.3 |
| Detector + Isolation Forest | 100 % | 444 km | 1.4 |

- **Against the trivial baseline:** it catches the same faults about as early, at **8× the false alarms**. At 9.3 per 1,000 km, an owner driving 40 km a day would get a false alert about every 3 days. The per-car baseline earns its keep by not nagging.
- **Isolation Forest (decision Q2): not promoted.** It adds no detections and no lead time, and adds false Watch. So scikit-learn stays out of the API image.

## Real noise: VED

**Injected faults** (18 cars with ≥ 30 qualifying trips; indicator-level ramps; SEED effects): vacuum
leak and dirty MAF both 100 % detected.

**Clean VED cars** (219 cars, 42,196 km):

| Rate per 1,000 km | Result |
|---|---|
| False Watch | **10.9** |
| False Service soon | **0.379**, under the 0.5 target thanks to the stricter rule |

Three things inflate these false alarms:
- VED series are short (about 20 trips per car), so a lot of the driving is in burn-in, against VED priors;
- about 10 % of VED cars run consistently lean or rich (step 1), so some of these "false" alarms may be real;
- notebook 03 found real trip-to-trip noise has heavier tails than a normal distribution.

**Real-car Watch alerts are the thing to tune in the field (Phase 9).**

## Fixes made during steps 2–3 (all found on the evaluation runs)

1. **Scoring per indicator, not on the car's combined level.** An already-open false alarm on one indicator hid real faults on another. Alerts are now per indicator (Phase 6's unit). Only indicators that can physically see the fault count as detecting it (`RELEVANT`).
2. **A fault with no code** (weak battery) had a NaN deadline, which Python treats as true, so no detection could ever count. Fixed, with a regression test.
3. **Censored warm-up:** a cold start that runs 20+ minutes without reaching 80 °C records its running time as "at least this long". A stuck-open thermostat went from 20 % to 100 % detected.
4. **The simulator numbered misfire monitors one too high** (cylinder 1 as 0xA2, not 0xA1). Fixed in `simulator/config/device.yaml`; the simulator's 71 tests pass.

## SEED values (to validate)

| # | Value |
|---|---|
| H4 | Burn-in: 10 values or 14 days |
| H5 | z-score, EWMA and CUSUM thresholds (the table above) |
| H6 | Raise on 2 of 3 trips; clear after 5 |
| H8 | Mode 06 monitor / test IDs and UASID scaling (`backend/app/config/health/mode06.yaml`) |
| H10 | Noise targets with no real data: resting 0.03 V, cranking 0.15 V, charging 0.05 V, idle peak coolant 2 °C, Mode 06 margins 0.05 |
| H11 | False-Watch limit 2 per 1,000 km for tuning |
| — | Fault onset after burn-in: day 20 / 600 km |
| — | VED injection effects: leak +25 / +8 / +15 %; MAF −22 % / +12 / +6 %; the "code" point at 60 % / 80 % of the ramp |
| — | Cold start not warm after 20 min = censored warm-up |
