# Phase 5 step 2: detection and the evaluation report (the PRD exit gate)

Notebook: `ml/notebooks/04_detection_eval.ipynb`, built by `_build_04_detection_eval.py`,
run 2026-11-25. Code:
- `ml/health/detect.py`: the detector, 10 unit tests;
- `ml/health/evaluate.py`: scoring, 3 tests;
- `ml/health/eval_set.py`: the simulated evaluation set.

The numbers are in `phase5_detection.yaml`; all settings are `SEED - validate`.

## Gate: 2 of 3, with the lead-time gap accepted by Wisdom (2026-12-04)

**Wisdom's decisions (2026-12-04):**
1. **Accepted the lead-time gap:** the 500 km target can't be met with the simulator's fault timings. Real lead time gets re-measured in the Phase 9 field test.
2. **Adopted the stricter Service-soon rule** (`z_ss` 9, `ewma_ss` 6). The notebook was re-run with it, and every number in this report reflects it:
   - **Watch-level results are unchanged.**
   - **Real VED cars:** false Service soon falls to 0.403 per 1,000 km.
   - **Held-out simulated cars:** Service soon arrives a little later. The stuck-open thermostat reaches it 60 % of the time instead of 80 %, and Service-soon leads are about 30–50 km shorter.

| PRD 5 target | Result (held-out cars only) | |
|---|---|---|
| Detect ≥ 70 % of injected gradual faults | **100 %** (7 Mode-01 faults × 5 profiles, each raised by an indicator that can see that fault) | PASS |
| Median lead ≥ 500 km before the **pending** code | **375 km** over 30 detected faults that set a code | **FAIL** |
| ≤ 0.5 false "Service soon" per 1,000 km on clean drives | **0.00** over 27,868 km (10 clean cars × 90 days) | PASS |

### Why the lead-time target can't be met here

Lead time can't be longer than the gap between a fault **starting** and its code going
**pending**. In the simulator's fault library that gap is short:

| Fault | Window: start → pending (median km) | Our lead (median km) | Share of the window |
|---|---|---|---|
| Stuck-open thermostat | 75 | 65 | 85 % |
| Vacuum leak | 333 | 289 | 84 % |
| Misfire | 453 | 225 | 43 % |
| Failing alternator | 481 | 419 | 89 % |
| Low coolant | 831 | 504 | 61 % |
| Dirty MAF | 820 | 732 | 91 % |
| Weak battery | (sets no code) | caught 5.5 days after it starts | — |

A perfect detector, alerting the moment each fault began, would score a median of **467 km**.
We score 375 km, using **85 % of the available window**. The 500 km target is out of reach
with these fault timings, whatever the detector.

The timings themselves are SEED P3, meaning plausible shapes rather than measured ones. A
real thermostat or vacuum leak may degrade more slowly than the simulator assumes. That
would give a longer window, which the detector would mostly turn into lead time.

**Proposed:** accept the gap as documented. Read the target as "use most of the window"
(85 % here), and re-measure the real lead time in the Phase 9 field test.

## The detector

Per car, per indicator:
- a burn-in baseline blended with the engine family's prior;
- a robust z-score (median and MAD);
- EWMA and CUSUM for slow drifts;
- hysteresis: 2 of 3 trips to raise, 5 healthy trips to clear.

Burn-in can't raise above Watch. Values are learnt only while healthy, so a fault isn't
absorbed into the baseline. While an anomaly is open, CUSUM is held at zero; it finds a
drift, it doesn't judge whether one persists.

**Chosen settings** (tuned on the tuning cars only, 16 of 32+16 settings explored):

| Setting | Value |
|---|---|
| `z_watch` / `z_ss` | 3.5 / **9.0** (Wisdom's decision; tuned value 7.0) |
| CUSUM allowance / Watch limit / Service-soon limit | 0.25 / 8 / 25 |
| EWMA λ / Watch / Service soon | 0.2 / 2.0 / **6.0** (Wisdom's decision; default 4.5) |
| Burn-in | 10 values or 14 days |
| Baseline window | 60 |

The more sensitive settings (`cusum_watch` 5) caught a little more on the tuning cars, but
raised false Watch to about 6.5 per 1,000 km, so they failed the Watch limit (SEED H11: 2).

## Against the trivial baseline, and the Isolation Forest

| Held-out | Detection | Median lead (pending) | False Watch / 1,000 km |
|---|---|---|---|
| **Detector** | 100 % | 375 km | **2.5** |
| Trivial (fixed population threshold, no baseline) | 100 % | 439 km | 8.6 |
| Detector + Isolation Forest | 100 % | 391 km | 2.8 |

- **Against the trivial baseline:** it catches the same faults a little earlier, at **3.4× the false alarms**. So the per-car baseline earns its keep by not nagging, not by catching more. At 8.6 false alerts per 1,000 km, an owner driving 40 km a day would get one about every 3 days.
- **Isolation Forest (decision Q2): not promoted.** It adds no detections; +16 km of median lead is under the 100 km bar, and it adds false Watch. So scikit-learn stays out of the API image.

## Real noise: VED

**Injected faults** (18 cars with ≥ 30 qualifying trips; indicator-level ramps; SEED effects):

| Fault | Detected | Median lead |
|---|---|---|
| Vacuum leak | 100 % | 248 km |
| Dirty MAF | 100 % | 388 km |

**Clean VED cars** (219 cars, 42,196 km), with the chosen settings:

| Rate per 1,000 km | Result |
|---|---|
| False Watch | **11.9** |
| False Service soon | **0.545**, just over the 0.5 target |

Three things inflate these false alarms:
- VED series are short (about 20 trips per car), so a lot of the driving is in burn-in, against VED priors;
- about 10 % of VED cars run consistently lean or rich (step 1), so some of these "false" alarms may be real;
- notebook 03 found real trip-to-trip noise has heavier tails than a normal distribution.

**Adopted (Wisdom, 2026-12-04): a stricter Service-soon rule.** `z_ss` 9 and `ewma_ss` 6
bring false Service soon on real VED cars to **0.403**. This doesn't change any Watch-level result above,
since the gate uses Watch, and the simulator's false Service soon is already 0. It *was* found
by looking at the real report data, so it's flagged as such, not quietly adopted.

## What isn't covered yet

**Ageing O2 sensor and catalyst** need Mode 06 (step 3). Through fuel trims alone they're
caught 80 % and 40 % of the time on held-out cars. They're left out of the target rate, and
step 3 adds the O2 response and catalyst monitor margins.

**Misfire** is caught 100 % at Watch, from idle RPM spread and fuel trims, but never reaches
Service soon. Mode 06 misfire counts per cylinder (step 3) should raise it properly.

## Three fixes made during this step (all found on the evaluation runs)

1. **Scoring per indicator, not on the car's combined level.** An already-open false alarm on one indicator hid real faults on another: weak battery scored 0 % although its indicators fired. Alerts are now per indicator (Phase 6's unit). Only indicators that can physically see the fault count as detecting it (`RELEVANT`).
2. **A fault with no code** (weak battery) had a NaN deadline, which Python treats as true. So no detection could ever count. Fixed, with a regression test.
3. **Censored warm-up:** a cold start that runs 20+ minutes without reaching 80 °C now records its running time as "at least this long", instead of no value. A stuck-open thermostat is exactly the case that never warms up. It went from 20 % to 100 % detected.

## SEED values (to validate)

| # | Value |
|---|---|
| H4 | Burn-in: 10 values or 14 days |
| H5 | z-score, EWMA and CUSUM thresholds (the table above) |
| H6 | Raise on 2 of 3 trips; clear after 5 |
| H10 | Noise targets with no real data: resting 0.03 V, cranking 0.15 V, charging 0.05 V, idle peak coolant 2 °C |
| H11 | False-Watch limit 2 per 1,000 km for tuning |
| — | Fault onset after burn-in: day 20 / 600 km |
| — | VED injection effects: leak +25 / +8 / +15 %; MAF −22 % / +12 / +6 %; the "code" point at 60 % / 80 % of the ramp |
| — | Cold start not warm after 20 min = censored warm-up |
