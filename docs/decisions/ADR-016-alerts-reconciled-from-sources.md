# ADR-016: Alerts are reconciled from their sources; severity is rules-only

- **Status:** Accepted (Phase 6, decisions Q2–Q5, 2026-12-05)
- **Date:** 2026-12-06

## Context

By Phase 6, four layers can each say "something is wrong":
- Phase 5 health anomalies;
- Phase 4 fault codes;
- Phase 3 services due;
- the device's critical packets.

The owner needs one list of alerts. Each must have a tier (Info / Watch / Service soon /
Stop safely), must not flap on and off, must not duplicate, and must close when the problem
is gone or fixed. PRD 5 says rules decide the tier; the LLM only explains it.

## Decision

1. **Desired-state reconciliation.** After every trip (`alerts.evaluate`), rules turn the
   sources into the alerts that *should* be open (`services/alerts/rules.py`,
   `config/alerts/rules.yaml`). The lifecycle compares that with what *is* open, and opens,
   escalates, de-escalates or resolves to match (`lifecycle.py`). A partial unique index
   allows one live alert per (car, rule, subject). Every change is an `alert_events` row.
2. **Tiers come from rules only:**
   - an anomaly's level;
   - a fault code's reviewed severity, with pending codes capped at Watch unless stop-safely (Q3);
   - maintenance: overdue / due → Watch, soon → Info;
   - codes cleared recently → Info;
   - critical packets → Stop safely, deterministic.
3. **Hysteresis on top of the sources':**
   - **escalating** is immediate;
   - **de-escalating** waits until the lower tier has held for 5 trips;
   - **re-opening** a resolved subject waits 7 days, unless the tier is higher or Stop safely (safety is never muted).
4. **Critical packets take a fast path.** The packet is stored, then `alert.critical` runs at priority 0 on a **fast-lane worker** that only takes priority-0 jobs, so it never waits behind a slow (LLM) job. The alert is then pushed. A repeat packet renews the alert; it auto-resolves after 3 trips without one.
5. **The owner closes with what was fixed.** "Resolve" (manager and above) records repair feedback (Layer 5 labels, PRD 5). "Repaired" closes the alert at once, even though the anomaly behind it needs ~17 trips to clear; the cooldown keeps it closed meanwhile.

## Why

- **Reconciling, not reacting to events:** re-running is harmless (no duplicates), late data that changes a source just changes the desired list, and alerts can't drift from their sources.
- **The fast lane meets PRD 9:** measured at 0.35 s from packet to notification with the main worker busy (`tests/test_alerts_pipeline.py`), against 30 s required. End to end through HTTP (a device packet, then a decrypted push), the Phase 6 gate measured 0.15 s (`ml/reports/phase6_gate.md`).

## Consequences

- **The stage costs a few queries per trip** (sources and live alerts), plus one maintenance forecast.
- **Critical alerts have no continuous source,** so they need their own trip-count resolve rule.
- **The weekly report and the API read alerts, never recompute them,** so what the owner sees always matches the last reconcile.
