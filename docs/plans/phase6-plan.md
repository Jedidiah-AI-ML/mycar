# Phase 6 plan: Layer 4 narrative and alerts (APPROVED 2026-12-05, DONE 2026-12-15)

**Decisions (Wisdom, 2026-12-05):** all seven open questions approved as recommended:
- **Q1:** email through Gmail SMTP with an app password, behind a small interface (**changed 2026-12-15 to Resend**, Wisdom's call: see the live result under step 6 and ADR-017's amendment)
- **Q2:** everyone with access to the car is notified (owner, managers, viewers), each able to turn things off
- **Q3:** pending fault codes capped at Watch unless the code is stop-safely
- **Q4:** LLM explanations for health and maintenance alerts, and the weekly tip, on (cached, grounded, $2 cap, template fallback)
- **Q5:** the notification policy:
  - Stop safely: push and email at any time;
  - Service soon: push outside 22:00–07:00 Lagos, plus email;
  - Watch / Info: in-app and the weekly report only;
  - at most 3 non-urgent pushes per car per day.
- **Q6:** a minimal local test page proves live push before the web app exists
- **Q7:** health score: 100 − 40 per Stop safely, −15 per Service soon, −5 per Watch, −5 per overdue service; 85+ Good, 60–84 Fair, under 60 Needs attention

**PRD 13, Phase 6:** severity rules, alert lifecycle with hysteresis, the critical-packet
fast path, health score, weekly report, web push and email.
**Exit gate:** end to end, an injected fault in the simulator → an alert at the correct tier
→ a push notification → a readable explanation.
**PRD 9 latency:** a `Stop safely` alert is pushed **within 30 s** of the critical packet
arriving; a trip's insights are updated within 5 minutes of upload.

**What already exists:**
- **Phase 2:** critical packets are stored and queued at priority 0, but the `alert.critical` job only writes to the audit log.
- **Phase 3:** maintenance forecasts (due / overdue).
- **Phase 4:** fault codes with reviewed severities and explanations, and the LLM layer (grounded, validated, cached, $2/month cap).
- **Phase 5:** health anomalies with Watch / Service soon levels, already with hysteresis.

There's nothing that turns these into **alerts**, tells anyone, or sums up the week.

**Rules from the PRD, carried over:** severity comes from **rules**; the LLM only explains
(principle 2). `Stop safely` is **deterministic** only. Every LLM call is logged, versioned
and capped, with a template fallback.

---

## What Phase 6 builds

```
sources                     rules (config/alerts/rules.yaml, SEED)        lifecycle
───────                     ──────────────────────────────────────        ─────────
health anomalies  ─┐
active fault codes ├──►  one desired alert per (car, rule, subject),  ──►  alerts table:
maintenance due    │      at a tier: info / watch / service_soon /         open → escalate →
codes cleared      │      stop_safely                                      resolved (or the
critical packets  ─┘      (critical: deterministic, fast path)             owner records a repair)
                                                    │
                       explanation: fault codes reuse Phase 4's; health ──► insights
                       alerts get `alert_explain.v1` (LLM, cached, capped) or a template
                                                    │
                       notify (policy by tier) ──► web push (VAPID) · email · in-app feed
                                                    │                     (notifications log)
weekly job ──► health score (a formula, not the LLM) + what changed + upcoming services
               + one tip ──► weekly report (in-app, and email if chosen)
```

**Pipeline:** assemble → summarise → health.score → dtc.interpret → **alerts.evaluate**.
**Fast path:** critical packet → `alert.critical` (priority 0) → Stop safely alert → push.

Not in Phase 6:
- the web app, PWA and its service worker (Phase 7). Push is tested against a minimal local page (Q6);
- WhatsApp and SMS (PRD 12);
- Layer 5 models. Only the repair-feedback **labels** are collected, as the PRD asks.

## Techniques introduced (plain English)

- **Desired-state reconciliation.** After each trip (and on each critical packet), the
  rules work out which alerts *should* be open for the car right now. That list is compared
  with what *is* open: new ones open, changed ones escalate, missing ones resolve. Re-running
  is harmless, and an alert can't be opened twice. It's the same idea as Phase 5's anomaly
  episodes.
- **Alert hysteresis, on top of the sources' own.**
  - **Re-opening:** a resolved alert can't re-open for the same subject within a cooldown, so it doesn't flap.
  - **Escalating:** an alert always escalates straight away.
  - **De-escalating:** it drops a tier only after the source has been lower for N trips.
- **Web push (VAPID).** The browser gives the app a subscription: an endpoint plus keys. To
  notify, the server signs a small message with its VAPID key and posts it to that endpoint.
  The browser vendor's push service delivers it, even if the app is closed. It's free, and
  no app store is involved.
- **A transparent health score.** It starts at 100 and subtracts fixed points per open alert
  by tier (e.g. Service soon −15). The formula and every deduction are shown, so the owner
  can see why it's 72. There's no model and no LLM in the number.
- **Notification budget.** Each tier has a channel policy. Non-urgent pushes are capped per
  day and held back during quiet hours, so the owner isn't nagged into turning
  notifications off. Stop safely is never held back.

## Steps (dependency order, each with its gate)

### Step 1: Alert rules, schema and lifecycle
| File | Purpose |
|---|---|
| `backend/app/config/alerts/rules.yaml` | **SEED.** One rule per source:<br>- **health anomaly:** its level → the alert tier;<br>- **fault code:** its definition's severity, with pending codes capped at Watch unless stop-safely (Q3);<br>- **maintenance:** overdue → Watch, due within 14 days → Info;<br>- **codes recently cleared:** under 50 km or 3 warm-ups since clearing → Info;<br>- **critical packets:** each kind → Stop safely.<br><br>Also the lifecycle numbers: cooldown, de-escalation trips, notification policy (Q5). |
| migration `0008_alerts` | `alerts`, `alert_events`, `notifications`, `push_subscriptions`, `notification_prefs`, `repair_feedback` (schema below) |
| `backend/app/services/alerts/rules.py`, `lifecycle.py` | Sources → desired alerts → reconcile (open / escalate / de-escalate / resolve), each change recorded in `alert_events` |

**Gate:** pytest:
- each source maps to the right tier;
- a pending code is capped at Watch unless stop-safely;
- reconcile is idempotent;
- escalation is immediate, de-escalation waits N trips, re-open waits for the cooldown;
- recording a repair resolves the alert at once (the Phase 5 note: an anomaly alone takes ~17 trips to clear).

✅ **Done 2026-12-05:** 18 new tests in `tests/test_alerts_lifecycle.py`.
- **`config/alerts/rules.yaml`** (SEED A1–A5) and **migration 0008**: 6 tables, 34 in all. The alerts table has a partial unique index allowing one live alert per (car, rule, subject); the database enforces it.
- **`services/alerts/rules.py`** turns the sources into the alerts that should be open:
  - open health anomalies, at their level;
  - active fault codes, one per code at its most serious status, pending capped at Watch unless stop-safely;
  - maintenance: overdue or due → Watch, soon → Info;
  - codes cleared under 50 km ago → Info.
- **The maintenance forecast** moved into `services/maintenance_vehicle.py` (`forecast_vehicle`), so the endpoint and the alerts compute it once and can't disagree. The 72 maintenance tests are unchanged and pass.
- **`services/alerts/lifecycle.py`** reconciles:
  - **opening:** a 7-day cooldown before re-opening, unless the tier is higher or Stop safely;
  - **escalating** at once, and **de-escalating** after 5 trips at the lower tier;
  - **resolving** when the source is gone;
  - **owner actions:** acknowledge, and resolve, where "repaired" closes the alert at once while the lingering anomaly stays quiet;
  - **critical alerts:** a repeat renews the alert, and it auto-resolves after 3 quiet trips, counted from `last_raised_at` (not `updated_at`, which acknowledging would move).

  Every change is an `alert_events` row.

### Step 2: The stage, and the critical fast path
| File | Purpose |
|---|---|
| `backend/app/jobs/handlers/alerts_evaluate.py` | New last pipeline stage: reconcile the car's alerts after each trip |
| `backend/app/jobs/handlers/alerts.py` | `alert.critical` rewritten: a Stop safely alert from the packet's kind and values (deterministic), then notify straight away |
| `backend/app/jobs/wake.py` (if needed) | Make sure a priority-0 job wakes the embedded worker at once (ADR-008's NOTIFY), so the 30 s target holds |

**Gate:** pytest:
- the stage opens, escalates and resolves alerts from real Phase 3–5 data;
- a critical packet creates a Stop safely alert, and a duplicate packet doesn't create a second;
- **packet → alert → notification queued in under 30 s** with the embedded worker (measured).

✅ **Done 2026-12-06:** 5 new tests in `tests/test_alerts_pipeline.py`.
- **A fast lane for urgent jobs.** The single embedded worker ran one job at a time, and a Stop-safely job could wait behind an LLM call (up to a minute).
  - **What it is:** a second embedded loop that claims only priority-0 jobs (`Worker(max_priority=0)`), woken with the main one (`wake.add`).
  - **No extra cost:** it sleeps like the main worker (ADR-008).
  - **Measured: 0.35 s** from packet to alert to notification while the main worker was busy in a 20 s job (PRD 9: 30 s).
- **`alerts.evaluate`** is the last pipeline stage: assemble → summarise → health.score → dtc.interpret → alerts.evaluate. Re-running it queues nothing new.
- **`alert.critical` rewritten:** the packet's kind becomes a Stop safely alert (deterministic). A retried or repeated packet renews the alert instead of duplicating it.
- **`alert.notify`:** one job per opened, re-opened or escalated alert, at priority 0 for Stop safely and 50 otherwise. It calls `services/notify.dispatch()`, which only logs until step 4.

### Step 3: Explanations and the health score
| File | Purpose |
|---|---|
| `backend/app/llm/prompts/alert_explain.v1.md` | For health-anomaly and maintenance alerts. The context is grounded (the indicator's plain name, its state, the car's make, model and engine, related active codes, banded usage), and has no personal data (as Phase 4). Fault-code alerts reuse the Phase 4 explanation. |
| `backend/app/services/alerts/explain.py` | Pydantic answer and grounding check (the tier must equal the rule's); cache by input hash (`insights`, kind `alert_explanation`); template fallback; $2 cap (shared) |
| `backend/app/services/alerts/score.py` + `config/alerts/score.yaml` | **SEED** formula and bands (Q7). Returns the score, the band and every deduction with its reason. |

**Gate:** pytest:
- explanations are schema-valid and grounded (fake LLM), with a template on any failure;
- the score's worked examples match by hand;
- the score is identical for identical alerts (no LLM in it).

✅ **Done 2026-12-06:** 14 new tests in `tests/test_alerts_explain.py`.
- **`alert_explain.v1`** explains health and maintenance alerts:
  - **Context (`services/alerts/context.py`):** strict, with no field for a VIN, owner, location or device. It holds **words, not values** ("lower than this car's usual", "a slow drift", "overdue", "every 5,000 km or 3 months"), so its cache key doesn't change with every trip or day.
  - **Grounding:** the tier must equal the rule's, and only the car's active codes may be mentioned.
  - **Cache:** `insights` (kind `alert_explanation`). Two rejected answers → the template, cached so it isn't re-bought; a skipped call (no key / over budget) → the template, not cached, so it's retried.
- **Fault-code alerts** reuse their Phase 4 explanation.
- **Stop safely and "codes cleared" are fixed templates only** (SEED A10, safety wording to check): no model, no delay, and wording that can't drift. The Stop-safely text says to wait until the engine has cooled and never to open a hot radiator cap.
- **Health score (`services/alerts/score.py`, `config/alerts/score.yaml`):**
  - 100 − 40 per Stop safely / 15 per Service soon / 5 per Watch, with a floor of 0;
  - bands: 85+ Good, 60–84 Fair, under 60 Needs attention;
  - every deduction carries a plain reason;
  - an overdue service is a Watch alert, so it costs 5 points once, not twice.
- **When explanations are made:** `alerts.evaluate` explains a health or maintenance alert when it opens or rises, before queueing its notification. This runs on the main worker, so it never delays a Stop-safely push.

### Step 4: Notifications (web push + email)
| File | Purpose |
|---|---|
| `backend/app/services/notify/push.py` | Web push with `pywebpush` (VAPID). An expired subscription (404 / 410) is removed. |
| `backend/app/services/notify/email.py` | Email through the provider chosen in Q1, behind a small interface (`send(to, subject, text, html)`) |
| `backend/app/services/notify/policy.py` | Who gets what (Q2 and Q5): the channel per tier, the daily push cap, quiet hours (never for Stop safely), and per-user preferences. Every send attempt is logged in `notifications`. |

**Gate:** pytest, against a **local fake push service** and a fake mailbox (no network):
- a Stop safely alert pushes and emails everyone it should, inside quiet hours too;
- a Watch alert doesn't push;
- the daily cap holds;
- a 410 removes the subscription;
- preferences are respected;
- every attempt is logged.

✅ **Done 2026-12-06:** 11 new tests in `tests/test_notify.py`, against a fake push service and a fake mailbox (no network).
- **Push:** `services/notify/push.py` uses `pywebpush` (VAPID), with `notify.vapid` to make a key pair. The payload carries no personal data, and a 404 / 410 removes the subscription.
- **Email:** `services/notify/email.py` sends through Gmail SMTP with an app password (Q1), behind one function, so changing provider is a settings change. Emails name the car by its nickname, never the VIN.
- **Policy (`services/notify.dispatch`)**, for each person with current access (Q2):
  - **push** at or above their tier (default Service soon), not in their quiet hours (default 22:00–07:00 in their time zone), and at most 3 non-urgent pushes per car per day;
  - **email** for Service soon and Stop safely;
  - **Stop safely** ignores quiet hours and the cap;
  - **an empty setting** turns its channel off: logged as skipped, never an error;
  - **every attempt** is a `notifications` row.
- **Safety:** tests force both channels off (`conftest`), so a real Gmail password in `.env` can never send from a test.
- **Two fixes along the way:**
  - `tzdata` is now a dependency (Windows and the slim image have no time-zone database; unknown zones fall back to WAT);
  - notification rows are stamped with dispatch's clock, the same one the daily cap counts with.
- **Compliance:** `docs/compliance/notifications-processing.md` (Gmail and the push services as processors; what each message contains).

### Step 5: Weekly report and the API
| File | Purpose |
|---|---|
| `backend/app/jobs/handlers/weekly_report.py` | Every Monday 07:00 Lagos per car: the score and its change since last week, alerts opened and resolved, upcoming services (Phase 3), and one tip. The tip comes from the LLM, grounded, from the week's facts, or from a curated tips list (Q4). Stored as an insight; emailed if the user chose that. It schedules itself for next week (no cron, ADR-008). |
| `backend/app/api/alerts.py` | `GET /vehicles/{id}/alerts` (open + recent, with explanation), `GET /vehicles/{id}/alerts/{alert_id}` (history), `POST .../acknowledge`, `POST .../resolve` with **repair feedback** (structured choices + free text, PRD 5 Layer 5 labels) |
| `backend/app/api/notify.py` | `POST/DELETE /me/push-subscriptions`, `GET /me/vapid-public-key`, `GET/PATCH /me/notification-prefs` |
| `backend/app/api/score.py` | `GET /vehicles/{id}/score`, `GET /vehicles/{id}/reports/weekly` (latest + list) |
| `backend/restfox/phase6_requests.py` | The Phase 6 request list |

**Gate:**
- pytest: the role matrix; a viewer can't resolve (manager+); repair feedback is stored and linked to the alert and its indicator history;
- the weekly report is complete for a car with no alerts and one with several;
- the Restfox list passes locally.

✅ **Done 2026-12-06:** 32 new tests in `tests/test_alerts_api.py`; Restfox **27/27** locally (Phase 4's 19/19 and Phase 5's 20/20 still pass).
- **Weekly report (`services/alerts/weekly.py`, the job `weekly.reports`):**
  - runs Monday 07:00 Lagos for the Monday-to-Monday just ended;
  - holds the score and its change, km and trips, alerts raised, resolved and open, services due within 30 days, and one tip;
  - the tip comes from the LLM (`weekly_tip.v1`, grounded in the week's facts) or else the curated list (`config/alerts/tips.yaml`, SEED A8);
  - stored as an insight, one per car per week, and emailed only to people who chose it;
  - **no cron:** `alerts.evaluate` queues next Monday's job once (a dedupe key), so a quiet fleet queues nothing (ADR-008).
- **Alerts API (`api/alerts.py`):**
  - **list and detail** carry each alert's explanation (fault codes: Phase 4's), with the score and its deductions; detail adds the history and repair feedback;
  - **acknowledge:** viewer and above;
  - **resolve:** manager and above, with repair feedback. Choices come from `config/alerts/repairs.yaml` (SEED A9) and are validated; "repaired" closes the alert at once; resolving twice is a 409;
  - **also:** `/score`, `/reports/weekly` and `/alert-repair-choices`.
- **`/me` (`api/notify.py`):**
  - the VAPID public key (and whether push is on);
  - push subscriptions: saving the same endpoint updates it, and a browser that changes hands moves to the new user;
  - notification preferences, with the Q5 defaults.
- **Bug found by the tests:** after a commit, an alert's `updated_at` comes from the database, so acknowledge and resolve now reload the alert before answering.

### Step 6: End to end + live
`scripts/phase6_gate.py`:
- **A slow fault:** a simulated car with a failing alternator → health anomaly → **Service soon alert** → explanation → push captured by the local fake push service, and an email in the fake mailbox.
- **A critical:** a car overheats → critical packet → **Stop safely alert pushed in under 30 s**.
- **A clean car:** gets no push.

Then deploy, and live:
- VAPID keys and the email settings go on Railway;
- the Restfox list passes;
- a real email arrives in Wisdom's inbox;
- a real push arrives in Wisdom's browser through a minimal local test page (Q6).

**Gate:** the report shows each alert's tier, latency and explanation; the live email and push arrive.

✅ **Local part done 2026-12-14:** `ml/reports/phase6_gate.md` **PASSED, 11 of 11** (3 Corollas over 35 days, LLM off).
- **How it was tested without Google or Gmail:** `scripts/fake_notify.py` runs a fake push service that decrypts the real VAPID-signed, encrypted pushes as a browser would, and a minimal fake SMTP server. The new setting `SMTP_STARTTLS` (default on) is turned off only for the fake server.
- **Alternator:** a Service soon alert on charging voltage at idle, one push and an email with a readable explanation.
- **Coolant:**
  - the device sent 9 critical packets;
  - **Stop safely pushed 0.15 s after the packet** (30 s required);
  - the email carried the fixed safety wording.
- **Clean car:** no push (Watch and Info alerts only, which stay in the app).
- **Privacy:** no personal data in any of the 6 pushes, and no VIN in any of the 6 emails. No dead jobs.

✅ **Live part done 2026-12-15:** Phase 6's exit gate is met.
- **Restfox phase 6 live: 27/27** against Railway.
- **A real push arrived** in Wisdom's Chrome on Windows through Google's push service (FCM), sent by the live API over VAPID. The test page is `tools/push-test/`, served on `localhost:3005`.
- **A real email arrived** in Wisdom's Gmail inbox, sent through Resend. The page showed `Push: sent | Email: sent`.
- **Changes the live test forced:**
  - **Gmail SMTP never worked live.** Gmail rejected the app password (535) even after a fresh one; SMTP ports 587 and 25 are blocked on Wisdom's network, and Railway may block SMTP too. Email now goes through **Resend's HTTPS API** (`EMAIL_PROVIDER=auto`); Gmail SMTP stays as a fallback, now with port 465 and app-password spaces stripped. ADR-017 was amended. No new bill: Resend's free tier.
  - **Until a domain is verified in Resend, email reaches only Wisdom's own address.** Verify one before other users get email (ADR-017, compliance note).
  - `POST /me/test-notification` sends a test push and email to the caller, at most once a minute; the web app's settings page can reuse it.
  - `python -m app.set_password <email>` sets a password from the command line and signs out other sessions; there's no reset email yet. Wisdom reset the admin account's password with it.
  - CORS on Railway now also allows `http://localhost:3005`; remove it once the web app exists.

## Phase 6 schema (migration 0008)

| Table | Key columns | Notes |
|---|---|---|
| `alerts` | `id`, `vehicle_id`, `rule`, `subject` (indicator / code / item / critical kind), `severity`, `state` (open / acknowledged / resolved), `opened_at`, `updated_at`, `resolved_at`, `resolved_by` (source / owner_repair), `source_ref` (anomaly / dtc event id), `last_notified_at` | One open alert per (vehicle, rule, subject), enforced by a partial unique index |
| `alert_events` | `alert_id`, `ts`, `kind` (opened / escalated / de-escalated / acknowledged / resolved), `from`, `to`, `actor` | The audit trail the owner sees |
| `notifications` | `id`, `alert_id` (or weekly report), `user_id`, `channel` (push / email), `status` (sent / failed / skipped), `reason`, `ts` | Every attempt; feeds the daily cap and the admin page |
| `push_subscriptions` | `id`, `user_id`, `endpoint`, `p256dh`, `auth`, `created_at`, `last_ok_at` | Unique endpoint; removed on 404 / 410 |
| `notification_prefs` | `user_id` PK, `push` bool, `email` bool, `min_push_severity`, `quiet_start`, `quiet_end`, `weekly_email` bool | Defaults from Q5 |
| `repair_feedback` | `id`, `alert_id`, `vehicle_id`, `user_id`, `went_to_mechanic`, `fixed` (structured list), `notes`, `created_at` | Layer 5 labels (PRD 5) |

Weekly reports and alert explanations go in the existing `insights` table (new kinds).

## Privacy (NDPA, PRD 10)

- **Push payloads hold no personal data**, only the alert's title and an id; the app fetches the details after login.
- **Email goes only to the account's own address,** and holds the car's nickname, never the VIN.
- **The email provider becomes a processor.** It's recorded in `docs/compliance/` with its transfer basis, as for the LLM in Phase 4.
- **LLM context:** the Phase 4 rule (technical facts only) is extended to alert explanations, with a test.

## Expected monthly cost

| Item | Estimate |
|---|---|
| Web push | **free** (browser vendors' push services) |
| Email | **free tier** (Q1: Gmail SMTP ~500 a day, or Resend / Brevo free tiers) |
| LLM: alert explanations + weekly tips | a few calls per car per week, ~$0.001 each → cents; inside the existing $2 cap |
| New dependency `pywebpush` | no bill |

**New monthly bill: none.**

## Open questions for Wisdom

1. **Email provider:**
   - **Gmail SMTP with an app password** *(recommended for the MVP: free, no domain needed, ~500 emails a day; your Gmail sends them)*;
   - **Resend's free tier** (3,000 a month; needs a domain you own to email anyone but yourself);
   - **Brevo's free tier** (300 a day).

   It sits behind a small interface, so switching later is one setting.
2. **Who is notified:** everyone with access to the car (owner, managers and viewers; viewers are often the drivers), each able to turn things off *(recommended: PRD 5 says the driver only gets an urgent alert if they have the app)*, or the owner only?
3. **Pending fault codes:** capped at **Watch** unless the code is stop-safely *(recommended: a pending code has been seen once and not confirmed)*, or the full tier at once?
4. **LLM in Phase 6:** explanations for health and maintenance alerts, plus the weekly tip, **on** *(recommended)*. They're cached, grounded, inside the $2 cap, with templates as the fallback. Or templates only?
5. **Notification policy** *(recommended defaults; each user can change them)*:
   - **Stop safely:** push + email at once, always (even in quiet hours).
   - **Service soon:** push (not 22:00–07:00 Lagos) + email.
   - **Watch / Info:** in-app and the weekly report only.
   - **Non-urgent pushes:** at most 3 per car per day.
6. **Live push test before the web app exists:** a minimal local test page (subscribe in Chrome, receive a real push through Google's push service) *(recommended: proves VAPID end to end now)*, or the fake push service only until Phase 7?
7. **Health score formula** (SEED; the deductions are shown to the owner). Start at 100 and subtract:

   | Open alert | Deduction |
   |---|---|
   | Stop safely | −40 |
   | Service soon | −15 |
   | Watch | −5 |
   | Info | 0 |
   | Each overdue service | −5 |

   The floor is 0. Bands: 85+ Good, 60–84 Fair, under 60 Needs attention. As proposed, or different weights?

## SEED values to validate

| # | Value | Where | Why unsure |
|---|---|---|---|
| A1 | Source → tier rules (pending cap, maintenance overdue = Watch, due within 14 days = Info) | `config/alerts/rules.yaml` | Product judgement |
| A2 | "Codes recently cleared": under 50 km or 3 warm-ups since clearing | same | Used-car check thresholds |
| A3 | Critical kinds → Stop safely, and the device's thresholds (coolant ≥ 115 °C, voltage < 11.8 V for 20 s) | same; device config (Phase 2 SEED) | Safety thresholds |
| A4 | Re-open cooldown 7 days; de-escalate after 5 trips lower | same | Anti-flap tuning |
| A5 | Notification policy, quiet hours 22:00–07:00, cap of 3 pushes a day | `config/alerts/rules.yaml` | Annoyance vs safety |
| A6 | Health score weights and bands (Q7) | `config/alerts/score.yaml` | Product judgement |
| A7 | Weekly report: Monday 07:00 Lagos | settings | Habit |
| A8 | Curated tips list (if LLM tips are off) | `app/knowledge/tips/` | Local knowledge |
| A9 | Repair-feedback choices (battery replaced, coolant topped up, spark plugs, …) | `config/alerts/repairs.yaml` | Mechanic vocabulary |

## New ADRs in this phase

- **ADR-016: Alerts are reconciled from their sources; severity is rules-only.** Covers desired-state reconciliation, the lifecycle and hysteresis, and why repair feedback closes an alert.
- **ADR-017: Notification channels and budget.** Covers web push over VAPID, the email provider, the policy per tier, quiet hours and the cap, and that push payloads carry no personal data.
