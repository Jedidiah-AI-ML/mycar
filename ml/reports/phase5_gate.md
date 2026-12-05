# Phase 5 gate: health scoring end to end

Run by `scripts/phase5_gate.py` on 2026-12-05 15:37 (50 days, 4 Corollas, faults from day 20). Local Docker stack only; LLM off.

**Result: PASSED**: 18 of 18 checks.

## Cars

| Car | Trips | Scored | Alerts | First relevant alert (backend) | Notebook's code | Lead before pending code |
|---|---|---|---|---|---|---|
| vacuum | 120 | 120 | 6 | ltft_b1 @ trip 61 | trim_idle_b1 @ trip 60 | 233 km |
| alternator | 125 | 125 | 2 | charging_v_idle @ trip 60 | charging_v_idle @ trip 60 | 428 km |
| thermostat | 119 | 119 | 5 | warmup_s @ trip 53 | warmup_s @ trip 53 | 27 km |
| clean | 124 | 124 | 2 | - | - | - |

## Checks

| Check | Result | Detail |
|---|---|---|
| vacuum: alert from a relevant indicator after the fault started | PASS | ltft_b1 on trip 61 (service_soon); fault from trip 54 |
| vacuum: before the pending code | PASS | lead 233 km |
| vacuum: same trip as the notebook's code (±1) | PASS | backend trip 61 (ltft_b1) vs notebook trip 60 (trim_idle_b1) |
| vacuum: no Service soon before the fault started | PASS | 2 earlier alerts: maf_idle_norm (watch), m06_o2_b1s1 (watch) |
| vacuum: GET /health shows it | PASS | overall service_soon, 4 open |
| alternator: alert from a relevant indicator after the fault started | PASS | charging_v_idle on trip 60 (service_soon); fault from trip 54 |
| alternator: before the pending code | PASS | lead 428 km |
| alternator: same trip as the notebook's code (±1) | PASS | backend trip 60 (charging_v_idle) vs notebook trip 60 (charging_v_idle) |
| alternator: no Service soon before the fault started | PASS | 1 earlier alerts: maf_idle_norm (watch) |
| alternator: GET /health shows it | PASS | overall service_soon, 2 open |
| thermostat: alert from a relevant indicator after the fault started | PASS | warmup_s on trip 53 (service_soon); fault from trip 50 |
| thermostat: before the pending code | PASS | lead 27 km |
| thermostat: same trip as the notebook's code (±1) | PASS | backend trip 53 (warmup_s) vs notebook trip 53 (warmup_s) |
| thermostat: no Service soon before the fault started | PASS | 3 earlier alerts: maf_idle_norm (watch), trim_cruise_b1 (watch), ltft_b1 (watch) |
| thermostat: GET /health shows it | PASS | overall service_soon, 3 open |
| clean car: no Service soon (1,351 km) | PASS | 0 Service soon, 2 Watch: ['ltft_b1', 'maf_idle_norm'] |
| no dead jobs | PASS | 0 dead |
| every car's trips were health-scored | PASS | vacuum 120/120, alternator 125/125, thermostat 119/119, clean 124/124 |

## Notes

- The notebook's code here is `ml/health` run on the very device data that was uploaded, with the backend's generated settings and priors (`backend/app/config/health/`).
- Simulated data has no added noise here (unlike notebook 04), so alerts come early; the realistic numbers are in `phase5_detection.md`.
- Took 1772 s.
