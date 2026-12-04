# ADR-015: Health indicators are computed in the pipeline from raw readings

- **Status:** Accepted (Phase 5, 2026-12-04)
- **Date:** 2026-12-04

## Context

Each trip's indicators need detail the per-minute summaries (ADR-012) don't keep:
- idle RPM spread inside a warm-idle window;
- the minimum of the 50 Hz cranking trace;
- the second the coolant reaches 80 °C;
- fuel trims only while the engine is warm and steady.

Raw readings are kept for 180 days after the car's newest trip (ADR-012).

## Decision

- The `health.score` stage computes a trip's indicators **from its raw readings** right after `trip.summarise`, while they certainly exist. The inputs are:
  - the 1 Hz and slow signals;
  - the cranking trace;
  - the trip's Mode 06 results (CAN, scaled on write);
  - the time parked before the trip.
- Only the values are kept (`trip_indicators`, ~15 small rows a trip), not the inputs.
- Re-assembling a trip (late data) re-runs the stage, which replaces that trip's values.

## Why

- **Exact:** these indicators can't be rebuilt from minute means.
- **Cheap:** one pass over one trip's rows, while they're hot.
- **Simple:** no second store, and nothing to keep in sync.

## Consequences

- **A new indicator or a changed gate** can be back-filled only for the last 180 days, by re-running `health.score` over those trips. Older trips keep their stored values.
- **Readings are 4-byte floats** (Phase 2, Q8). Indicators computed from the database match the notebook's to about 1e-4, not bit for bit. The reproduce test checks the logic on the notebook's own arrays (to 1e-6), and the database path to 1e-4.
