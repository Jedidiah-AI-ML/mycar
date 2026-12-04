# ADR-014: Health detection uses per-car robust baselines, drift detectors and hysteresis, replayed from history

- **Status:** Accepted (Phase 5, decisions Q2 and Q4, 2026-11-25; settings 2026-12-04)
- **Date:** 2026-12-04

## Context

Layer 3 watches a car between fault codes (PRD 5). Each trip gives up to ~20 indicator
values: charging voltage, fuel trims, warm-up time, Mode 06 margins and so on. Healthy cars
differ a lot from each other (notebook 03: fuel trims vary 2–3.5× more between cars than
within one), and real trip-to-trip noise has heavy tails. Faults develop over days or
hundreds of km. An alert that cries wolf gets ignored.

## Decision

1. **Per car, per indicator.**
   - **Baseline:** the median and MAD of the car's own last 60 healthy values (a robust z-score).
   - **Burn-in:** for the first 10 values or 14 days, a blend with the engine family's prior. During burn-in nothing rises above Watch.
   - **Learning:** values are learnt only while healthy, so a fault isn't absorbed into "normal".
2. **Slow drifts:** an EWMA and a CUSUM run on the z-scores. While an anomaly is open, CUSUM is held at zero: it finds drifts, it doesn't judge persistence.
3. **Hysteresis:** a level is raised when seen on 2 of 3 trips, and clears after 5 normal trips in a row.
4. **Rules set the state; Isolation Forest isn't used.** Notebook 04 found it adds no detections or lead time and adds false alarms, so it isn't shipped (decision Q2).
5. **Replay, don't keep a running state.** After each trip the `health.score` stage stores that trip's indicator values. It then re-runs every indicator's whole series for the car, in trip order. `baselines` and `anomalies` are rewritten from the result, with anomaly episodes keyed by (indicator, opening trip).
6. **The code is the notebook's code.** `ml/health/detect.py` and `indicators.py` are promoted unchanged in logic. The settings and priors are generated from the notebook reports (`ml.health.promote`). A reproduce test (`tests/test_health_scoring.py`) checks the backend matches the notebook on saved fixtures.

## Why

- **Robust baselines** (median and MAD) ignore the odd bad trip; mean and standard deviation don't.
- **Per car, not population thresholds:** notebook 04's fixed population thresholds caught the same faults, with 8× the false alarms.
- **Replay vs. a stored running state:**
  - **Same answer:** the result is always exactly what the notebook would compute, even after late data re-assembles an old trip, or a bug fix changes an indicator.
  - **No hidden state** to corrupt, migrate or drift.
  - **Cheap:** a car has a few hundred values per indicator, so a replay takes milliseconds.
- **The settings came from held-out cars:**
  - 100 % of the 9 library faults detected;
  - 0 false Service soon, and 1.2 false Watch per 1,000 km;
  - on real VED cars, false Service soon is 0.38 per 1,000 km.

## Consequences

- **Replay cost grows with history.** At ~2 trips a day it stays well under a second for years. If it ever doesn't, replay from a checkpoint (the last 60 values plus the burn-in state).
- **Clearing takes about a week after a big fault.** After a large excursion, an anomaly clears only once the EWMA has decayed and then 5 normal trips have followed. For a charging collapse that's ~17 trips after the repair. Phase 6 can close an alert sooner when the owner records the repair.
- **Thresholds are SEEDs (H4–H6, H11) tuned on simulated faults with real-level noise.** Real-car Watch rates are the thing to tune in the Phase 9 field test.
