# ADR-010: Device upload order and clock handling

- **Status:** Accepted (Phase 2 step 5; carries over to the Phase 8 firmware)
- **Date:** 2026-11-17

## Context

The emulated Freematics (step 5) and later the real AutoCare firmware buffer batches in
flash and upload them over a patchy cellular link. Two firmware choices affect what the
gateway must handle.

## Decision

1. **Upload order: freshest first after an outage.** When coverage returns with a backlog,
   the device sends the newest batch first, then drains the backlog oldest-first.
   Critical packets jump the whole queue. When flash is full, the **oldest** batch is
   dropped.
2. **Retries:** a lost request or lost reply backs off from 5 s, doubling up to 5 min.
   A lost reply means the same batch (same key) is sent again; the server's idempotency
   handles it (ADR-006). `sent_at` and `gnss_time` are refreshed on every attempt, so the
   server always gets a current clock pair.
3. **Clock:** the device keeps its own clock, which drifts (±20 ppm, SEED) and restarts at
   0 (1970) when the RTC loses power on a reboot. It is set from a GNSS fix or from the
   ack's `server_time`, but **only at a batch boundary**, so times inside one batch never
   jump. The server does the real correction (step 8), using `sent_at` against receive
   time and `gnss_time`.

## Why

- Freshest first: the dashboard and alert rules care most about *now*. After a 2-hour
  dead zone, the owner should see the current state in seconds, not after the backlog
  drains. Old data still arrives; trip assembly (step 9) is order-independent.
- Dropping the oldest when flash is full keeps recent data, which matters more for alerts.
  At about 3 KB per minute of driving, 4 MB of flash holds roughly 20 driving hours.
- Correcting the clock only between batches keeps every batch internally consistent, so
  the server can shift a whole batch by one offset.

## Consequences

- The gateway must accept out-of-order and duplicate batches. The simulator produces both:
  in 5 car-weeks, 79 duplicates and 69 out-of-order arrivals.
- Batches can carry 1970 timestamps until the first fix or ack after a reboot. The step 8
  skew correction must handle that case, not just small drift.

## Amendment (2026-12-04, Phase 5 step 6): `sent_at` is on the batch's own clock

**Found by the Phase 5 gate.**
1. A device recorded part of a trip with a correct clock, then lost coverage.
2. It rebooted before uploading, and the reboot reset its clock to 1970.
3. It uploaded the backlog stamped with the *new* clock.

The server compared that clock with its own time and shifted batches whose times were
already right, by up to 2 hours. That moved one trip's warm-up from 744 s to 7,160 s and
raised a false "Service soon". It hit 12 trips in 4 cars × 50 days (about 1 in 40). Two
things had hidden it:
- the simulator sent `max(now, t0)`, which turned "56 years" into "the upload delay";
- the contract rejects `sent_at < t0`, so a real device would have had those batches refused forever.

**The rule:** a clock offset is only valid for times stamped by the same clock.

- **Within one boot (device):** `sent_at` is reported **on the clock that stamped the batch**. That's the device clock now, minus the corrections applied since the batch was made; the firmware knows those, because it applies them only at batch edges. The existing correction then holds unchanged.
- **Across a reboot (new optional field):** the old clock is gone. The device reports its current clock and adds **`sent_boot`**, the boot counter at upload, refreshed per attempt like `sent_at`. When `sent_boot` differs from the batch's `boot`, the server:
  - doesn't use `sent_at` to correct the batch;
  - applies the offset **already learned for the batch's own boot**, from that boot's latest stored batch;
  - keeps the times as sent, if nothing was learned yet;
  - skips the `sent_at ≥ t0` check (`gateway/store.py: learned_offset`).
- **Backward compatible:** older firmware that never sends `sent_boot` is treated exactly as before.
- **Critical packets** carry `sent_boot` too, with the same rule.

**Remaining limit:** a batch made under a 1970 clock in a boot that never sent anything live,
then sent from a later boot, keeps its 1970 times. Its readings land outside any real trip
window and don't affect health. The Phase 8 firmware can persist the last known offset to
flash to close this.
