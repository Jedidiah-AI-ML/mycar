# Phase 6 gate: fault -> alert -> push -> explanation

Run by `scripts/phase6_gate.py` on 2026-12-06 17:02 (35 days, 3 Corollas). Local Docker stack, a local fake push service (real VAPID-signed, encrypted pushes, decrypted as a browser would) and a local fake mail server. LLM off: explanations are the templates.

**Result: PASSED**: 11 of 11 checks.

## Cars

| Car | Alerts | Pushes | Emails |
|---|---|---|---|
| alternator | codes_cleared (info), maf_idle_norm (watch), charging_v_idle (service_soon) | Service soon: Charging voltage at idle | AutoCare Service soon: Charging voltage at idle on Gate alternator car |
| coolant | codes_cleared (info), maf_idle_norm (watch), ltft_b1 (watch), trim_cruise_b1 (watch), coolant_idle_peak_c (service_soon), overheat_s (service_soon), coolant_high (stop_safely), P0217 (stop_safely), P0217 (stop_safely), idle_rpm_std (watch) | Service soon: Time overheating; Stop safely: Stop-safely warning: coolant high; Stop safely: Fault code P0217 (The engine is overheating); Stop safely: Fault code P0217 (The engine is overheating); Service soon: Hottest coolant temperature at idle | AutoCare Service soon: Time overheating on Gate coolant car; AutoCare Stop safely: Stop-safely warning: coolant high on Gate coolant car; AutoCare Stop safely: Fault code P0217 (The engine is overheating) on Gate coolant car; AutoCare Stop safely: Fault code P0217 (The engine is overheating) on Gate coolant car; AutoCare Service soon: Hottest coolant temperature at idle on Gate coolant car |
| clean | codes_cleared (info), ltft_b1 (watch), maf_idle_norm (watch), trim_cruise_b1 (watch) | none | none |

## Checks

| Check | Result | Detail |
|---|---|---|
| alternator: Service soon alert on charging voltage | PASS | codes_cleared info, maf_idle_norm watch, charging_v_idle service_soon |
| alternator: push received (VAPID-signed, decrypted) | PASS | 1 matching of 1 pushes |
| alternator: email with a readable explanation | PASS | AutoCare Service soon: Charging voltage at idle on Gate alternator car |
| coolant: the device sent a critical packet | PASS | 9 packets |
| coolant: Stop safely alert | PASS | coolant_high stop_safely |
| coolant: Stop safely pushed within 30 s of the packet | PASS | 0.15 s |
| coolant: Stop safely email, with the fixed safety wording | PASS | AutoCare Stop safely: Stop-safely warning: coolant high on Gate coolant car |
| clean car: no push | PASS | 0 pushes; alerts: codes_cleared (info), ltft_b1 (watch), maf_idle_norm (watch), trim_cruise_b1 (watch) |
| no personal data in any push | PASS | 6 pushes, 0 with personal data, 0 undecryptable |
| no VIN in any email | PASS | 6 emails |
| no dead jobs | PASS | 0 dead |

## The Service-soon email (as received)

```
Subject: AutoCare Service soon: Charging voltage at idle on Gate alternator car

Service soon: Charging voltage at idle

AutoCare noticed that charging voltage at idle is lower than this car's usual (a sudden change). It's an early sign: the car may still drive normally for now.

What to do now: Have it checked within the next few days. Driving on can make it worse or waste fuel.

Details: http://localhost:3000/vehicles/3b454f23-5dde-4662-8437-0604a0398636/alerts/3

You get this because you have access to this car in AutoCare. You can turn emails off in your notification settings.
```

## Notes

- Took 1087 s.
