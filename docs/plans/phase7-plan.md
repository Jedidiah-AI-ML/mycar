# Phase 7 plan: Web app + demo (APPROVED 2026-12-15)

**Decisions (Wisdom, 2026-12-15):** all seven open questions approved as recommended:
- **Q1:** Next.js (App Router) + TypeScript + Tailwind; no UI kit; hand-written SVG charts.
- **Q2:** same-origin proxy (Vercel rewrites `/api/*` to the API host (Render since ADR-019)); refresh token in an `httpOnly` cookie, access token in memory.
- **Q3:** daily time-shifted replay keeps the demo current.
- **Q4:** "Watch a drive" replays a stored trip in the demo, in the browser.
- **Q5:** invite links (single use, 7 days), shared however the owner likes.
- **Q6:** a small read-only admin page (LLM spend, notifications, device dashboard).
- **Q7:** no domain for now; stay on `*.vercel.app` and `*.railway.app`.

**Scope (PRD 13):** the Next.js PWA covers:
- onboarding, device claim, the vehicle overview and live status;
- maintenance, insights and alerts, fault codes, and the Quick Health Scan button;
- sharing, the fleet view and repair feedback;
- a **public demo mode** with replayed simulator data.

**Exit gate (PRD 13):**
- **usable on phone browsers on a slow network;**
- **the demo link works logged out;**
- **Wisdom signs off a walkthrough.**

This plan turns each of those into something measurable (step 6).

**Stays out of scope (PRD 12):** no mobile app, no Bluetooth or Web Bluetooth, no SMS or WhatsApp sending, no payments. There's no password-reset email until a Resend domain exists (see Q7). Until then, `python -m app.set_password` covers resets.

## What already exists (Phases 1 to 6)

The API covers most screens already:
- **accounts:** auth, `/me`, consents and export;
- **cars and devices:** vehicles, sharing (`/access`), device claim and status (online, signal, data used, capabilities);
- **car data:** maintenance and service records, trips, fault codes, health indicators;
- **alerts:** alerts with explanations, the score, weekly reports, notification settings and push subscriptions.

The device protocol already carries a `health_scan` command, and the simulator answers it.

**Missing, and built in step 1:**
- live status and the plain-word status tiles;
- a user-facing way to start a Quick Health Scan and read its result;
- a fleet summary;
- a read-only demo account;
- a refresh-token cookie for the browser;
- invite links (if Q5 is approved).

## Architecture

```
Phone / desktop browser
   └─ Next.js PWA (Vercel, free Hobby plan)
        ├─ pages: static where possible, client-side data fetching (small JS)
        ├─ service worker: web push + offline "last seen" cache
        └─ /api/*  ──rewrite (same origin)──▶  FastAPI on Render (unchanged API)
                                              └─ Neon Postgres (sleeps when idle)
```

- **Same-origin API through a rewrite (Q2):** the browser only ever talks to the web app's own domain. Vercel forwards `/api/*` to the API (Render, ADR-019), so cookies are first-party and CORS isn't needed for the app at all.
- **The access token lives in memory; the refresh token lives in an `httpOnly` cookie** that JavaScript can't read (ADR-018).
- **Live status polls every 5 s** only while the page is visible and a trip is in progress. It stops after 10 minutes, so Neon can still sleep (ADR-008).

## Techniques introduced (plain English)

- **PWA + service worker:** a small script the browser keeps running for the site. It lets the app be "installed" to the home screen, receive push notifications while closed, and show the last-seen state when the network is gone.
- **Same-origin proxy (rewrite):** the web app forwards `/api/...` calls to the backend, so the browser thinks it's one site. That lets us use a secure cookie for the login without fighting cross-site cookie rules (Safari blocks them).
- **httpOnly refresh cookie:** the long-lived login token sits in a cookie the page's own JavaScript can't read, so a script injected into the page can't steal it. The short-lived access token stays in memory and is renewed silently.
- **Stale-while-revalidate:** show the cached copy at once, fetch a fresh one in the background, then swap it in. On slow 3G the screen never sits blank.
- **Playwright end-to-end tests:** a real browser, driven by a script, clicks through the app (sign up, add a car, see an alert) against a local stack. It's the web equivalent of the Restfox list.
- **Lighthouse with throttling:** Chrome's page auditor, run with a simulated slow phone and network. It gives repeatable numbers for "usable on a slow network".
- **Time-shifted replay (demo):** we pre-generate weeks of simulated driving once. Each day, a job feeds the next day's slice to the gateway, with timestamps moved to "today", so the demo always looks current without an always-on simulator.

## Steps (dependency order, each with its gate)

### Step 1: Backend for the web app

| File | Purpose |
|---|---|
| `app/api/auth.py` | **Cookie mode:** when the request comes from the web app, `login` / `refresh` / `logout` set or clear an `httpOnly; Secure; SameSite=Lax; Path=/api/auth` refresh cookie, and `refresh` accepts it. The JSON-body mode stays for Restfox and scripts. |
| `app/api/live.py` | `GET /vehicles/{id}/live`: latest values of a few signals (speed, RPM, coolant, battery voltage), whether a trip is in progress, last seen, and the **status tiles** ("Engine temperature: normal / high", "Battery: normal / low", "Charging: normal / low", "Fault codes: none / 2 stored") from `config/web/tiles.yaml` (SEED W1). |
| `app/api/scan.py` | `POST /vehicles/{id}/health-scans` (manager+; one at a time; 409 if the device lacks `remote_commands`) queues a `health_scan` device command. `GET .../health-scans/{id}` gives the status (queued / sent / done / failed / unsupported) and, once done, the report: codes (stored, pending, permanent), readiness monitors, codes-recently-cleared, a battery/charging snapshot and a Mode 06 summary, built from the data the scan produced. |
| `app/api/fleet.py` | `GET /fleet`: every car the user can see, with score, band, worst open tier, open alert count, device online and last trip, **sorted by urgency** (Stop safely first, then score). |
| `app/api/demo.py` + `app/api/deps.py` | `POST /demo/session` (no login; rate-limited) returns a short-lived token for the demo user. A **read-only guard**: any write by an `is_demo` user is a 403, enforced centrally in the auth dependency, not per route. |
| `app/api/admin.py` | `GET /admin/overview` (admin only, Q6): LLM spend this month against the $2 cap, notifications sent and failed by channel, and per device: last seen, batches per hour, failures, data used. Read-only, from existing tables. |
| `app/api/invites.py` + migration `0009_invites` | *If Q5 is approved:* the owner creates an invite link (role, 7-day expiry, single use) and shares it however they like (WhatsApp, etc.). The recipient signs up or logs in and accepts. Audited like other access changes. |

**Gate:**
- pytest: cookie refresh and rotation; the role matrix for scan, fleet and live; the demo guard (every write route returns 403 for a demo user, checked by walking the route table); scan flow with the simulator's command reply; invite expiry and single use.
- Restfox `phase7_requests.py` passes locally and live.

✅ **Done 2026-12-18.** Locally 2026-12-15; **live on Render 27/27** (`https://autocare-api-ip7s.onrender.com`, DB at migration head):
- **New tests (20):**
  - `test_auth_cookie.py` (5): the cookie is httpOnly, Secure, Lax, on `/api/auth`, 30 days; it rotates; reuse ends every session; it's ignored without the web header; JSON mode is unchanged.
  - `test_demo.py` (3): the session works logged out and is rate-limited; **every write route in the OpenAPI document returns 403 for the demo account** (walked automatically, so a new route can't slip past).
  - `test_live.py` (5): live values only inside the 2-minute window; the tiles combine thresholds with open alerts (a 14.1 V charging tile with an open Service-soon alert is never "Normal").
  - `test_scan.py` (3): roles, one scan at a time, the report (codes with meanings, readiness, codes recently cleared, battery, Mode 06), unsupported and incapable devices.
  - `test_web_api.py` (4): the invite lifecycle (single use, expiry, cancel, already shared), the fleet sorted by urgency, the admin overview hidden from non-admins.
  - `test_migrations.py` updated: it now expects 35 tables.
- **Restfox Phase 7 list: 27/27 locally.**
- **Built as planned, with these specifics:**
  - The scan report is computed when read, from data the pipeline already stores (no new table).
  - Invite tokens are hashed like refresh tokens, and accepting locks the invite row, so two people can't both use one link.
  - Migration `0009_invites` reuses the `vehicle_role` enum, and a CHECK forbids owner invites.
- **Gap, for step 4:** the admin overview counts failed device *commands* per device, but rejected uploads aren't stored anywhere yet, so there's no "upload failures" count. It's flagged for when the admin screen is built.
- **ADR-018 written** (web login).
- **2026-12-18: Railway's trial ended and the account was paused** before the live run. Moved hosting to Render's free plan (ADR-019, `render.yaml`, `docs/deploy-render.md`); the live run happens on Render. The demo ADR is renumbered to ADR-020.

### Step 2: Web app skeleton, auth and onboarding

| Path | Purpose |
|---|---|
| `web/` | Next.js (App Router, TypeScript), Tailwind, **no UI kit**, **no chart library** (hand-written SVG sparklines) (Q1). |
| `web/lib/api.ts` | Typed client generated from the API's OpenAPI document (`openapi-typescript`, dev-only), silent token refresh, retries with backoff for flaky networks. |
| `web/app/(auth)/` | Sign up, log in, log out; **consent-first onboarding** (the three NDPA consents, separately, PRD 10). |
| `web/public/manifest.webmanifest`, `web/app/sw.ts` | Installable PWA: icon, name, theme; service worker for push and the last-seen cache. |
| `web/next.config.ts` | The `/api/*` rewrite to the API on Render; security headers. |

**Gate:**
- Vitest: the API client (refresh on 401, retry and backoff).
- Playwright against the local stack: sign up → consents → empty garage → log out → log in.
- The first-load JS budget is checked in CI (`next build` output, SEED W3).
- A Vercel preview deploy works against the live API.

✅ **Done 2026-12-20.** Locally 2026-12-18; **live on Vercel** (`https://mycar-sigma.vercel.app`, proxying to Render): Playwright 4/4 (desktop + phone), including sign-up → garage → log out → log in, with the test account deleted afterwards.
- **Built:**
  - `web/`: Next.js 16.5 (App Router, Cache Components on), Tailwind 4, system fonts, no UI kit.
  - `/api/*` rewrite to `API_ORIGIN`, plus security headers.
  - `lib/api.ts`, typed from `openapi.json` via `openapi-typescript`:
    - the access token stays in memory, with one shared silent refresh on 401;
    - GETs retry with backoff through a Render cold start;
    - writes are never retried, but wake the server with `GET /health` first after 10 quiet minutes, so a rotated refresh token is never replayed;
    - a "Waking up the server" banner shows while the API is asleep.
  - Pages: landing, consent-first sign-up (3 separate unticked boxes; only the required one blocks), log in, empty garage, log out.
  - PWA: manifest, icons (gauge on teal, plus a maskable one), `public/sw.js` with push and notification click.
- **Backend addition:** `GET /consent-texts` (no login), so the consents show before sign-up. It has a pytest and Restfox request 28.
- **Gate:**
  - **Vitest 12/12:**
    - refresh on 401, the shared refresh, sign-out when the refresh is refused;
    - GET backoff (1, 2, 4 s…), with no retry for writes;
    - the wake-up call before a write after a quiet spell;
    - FastAPI error messages made readable.
  - **Playwright 4/4** (desktop + Pixel 7), against local FastAPI + Postgres and the production build:
    - sign up → consents → empty garage → reload stays signed in → log out → `/garage` bounces to login → wrong password message → log in;
    - the cookie is httpOnly on `/api/auth` and invisible to `document.cookie`;
    - the manifest, icons and `sw.js` headers are served.
  - **JS budget (W3, revised by Wisdom 2026-12-18):** every page is 177–179 KB in total (cap 200). The framework is 169 KB; our code is 8–10 KB (cap 40).
  - **Restfox phase 7: 28/28 locally.**
  - **CI:** `.github/workflows/web.yml` runs lint, typecheck, Vitest, build and budget.
- **Found on the live run:**
  - **Render's free tier had an outage** on 2026-12-18 (free services not spinning up) and returned 502 for several hours. It wasn't our bug, but it's the risk of a free host.
  - **Sign-up and log in take about 2.5 s each on Render's 0.1 CPU** (password hashing), so live E2E runs one test at a time with 30 s waits. Step 6 measures this for real users.
  - **On this machine, `localhost` resolves to IPv6 and Docker's IPv6 forwarding hangs,** so local configs use `127.0.0.1`.

### Step 3: Car screens

| Screen | Content |
|---|---|
| **Garage** | The user's cars; with two or more, it becomes the fleet view, sorted by urgency (PRD 6.11) |
| **Add a car** | Make, model, year, engine; VIN optional (the device reads it later); odometer at install; the last service per item (PRD 6.2) |
| **Claim a device** | Device ID and claim code, typed or **scanned from the QR label** (the browser's camera barcode reader where supported, else typing). Then the device card: online, last seen, signal, data used this month |
| **Overview** | Score and band with its deductions; status tiles; latest trip; **live status** while driving; a notice when a capability is missing ("This device can't read Mode 06, so …", PRD 7) |
| **Maintenance** | Due in km and by date; mark a service done; service history; odometer correction |
| **Fault codes** | Stored and pending, each with its explanation (Phase 4) |
| **Health** | Indicators with a sparkline and a plain label ("normal for this car" / "drifting") |

**Gate:** Playwright against the local stack seeded by the simulator (one car with a developing fault, one healthy). Every screen renders real data; live status updates during a simulated trip; the claim flow works end to end.

**Step 3 record (done 2026-12-20, local; not yet deployed):**

- **Seed:** `scripts/web_seed.py` rebuilds a throwaway `autocare_web` database (local Docker, never Neon) and drives its own API.
  - Accounts: owner, viewer (shared on the Camry) and admin.
  - Cars, simulated for 35 days each:
    - a healthy Corolla;
    - a Camry with a failing alternator (from day 20) and a stuck-open thermostat (from day 28).
  - The pipeline raised alternator, cooling and warm-up alerts on the Camry, plus P0128 stored, pending and permanent. The run takes about 11 minutes.
  - Local test credentials go to the git-ignored `web/tests/e2e/.seed.json`.
- **Screens:**
  - **Garage:** reads `GET /fleet`, most urgent first.
  - **Add a car:** in 3 steps (car → last service per item → device).
  - **Device:** claim with a QR scan through `BarcodeDetector` where available, otherwise typed; then the device card.
  - **Overview:**
    - live panel polling at the API's `poll_after_s` while driving, every 60 s while parked, only while the tab is visible, and stopping after 10 min (W2);
    - tiles, score deductions, latest trip, capability notices.
  - **Maintenance:** mark done, history, odometer correction.
  - **Fault codes:** with explanations.
  - **Health:** sparklines against the car's own ±2σ band, with a plain label.
  - **Viewers** see no write buttons.
- **Gate:**
  - **Vitest 16/16:** the QR label parser, capability notices and formatting.
  - **Playwright 18 passed, 2 skipped by design**, against the seeded DB:
    - garage order;
    - overview tiles and score;
    - health band and labels;
    - P0128 with its explanation;
    - mark a service done;
    - live speed updating from 52 to 67 km/h after two device batches stamped "now";
    - add a car → last service → wrong claim code refused → claim → device card;
    - the viewer is read-only and can't open the owner's other car.

    The live and claim tests run on desktop only, because they write to shared seeded devices.
  - **JS budget:** car pages are about 181 KB in total; our own code is 12.4 KB at most (cap 40).
- **Found:**
  - **A wrong claim code returns 403,** deliberately the same as an unknown device, so IDs can't be probed. The UI maps it to a plain message.
  - **Next 16 drops a page from its instant-navigation check if the layout hides it until sign-in is known.** Only the car header is gated now; the pages' data calls wait for sign-in themselves.

### Step 4: Alerts, notifications, sharing, account

| Screen | Content |
|---|---|
| **Alerts feed + detail** | By tier; the explanation; the history; acknowledge; **resolve with repair feedback** (the structured choices + free text, PRD 5 Layer 5) |
| **Weekly reports** | Latest and past |
| **Quick Health Scan** | A button (manager+), progress while the device answers (it may be asleep: "runs on the next drive"), then the report |
| **Notifications** | Turn on push for this device (subscribe), preferences (tiers, quiet hours, weekly email), "send me a test"; the PRD 5 limitation stated plainly ("urgent alerts reach a driver only if they installed the app with notifications on") |
| **Sharing** | Who has access (manager+), invite (Q5), change role, remove, leave |
| **Account** | Consents (revocable), export my data, delete my account |
| **Admin** (admins only, Q6) | One read-only screen from `/admin/overview` |

**Gate:**
- Playwright: resolve with feedback; the viewer and manager role differences are visible in the UI; a scan on a simulated car completes.
- **A real push to the installed PWA** on Wisdom's phone (Android Chrome), replacing `tools/push-test/`, which is then deleted.

**Step 4 record (built 2026-12-20, local):**

- **Screens:**
  - **Alerts:** a feed grouped by tier, with recently resolved below.
  - **Alert detail:**
    - explanation, history, and "Mark as seen";
    - managers and owners close an alert with repair feedback: repaired or not, a mechanic or not, the repair choices, and notes.
  - **Reports:**
    - Quick Health Scan (manager+): queued → "runs on the next drive" → the report;
    - weekly reports with score change, km, alerts, services due and the tip.
  - **Sharing:**
    - managers see who has access;
    - the owner changes roles, removes people, and makes or cancels invite links (shown once, with copy and share);
    - anyone else can leave.
  - **Invite page `/invite/{token}`:** a public preview, then sign up or log in and come back to accept.
  - **Settings:**
    - push on or off for this browser, with the PRD 5 limitation in plain words;
    - preferences (tier, quiet hours, email, weekly email) and "send me a test";
    - consents (the required one can't be withdrawn);
    - data export; account deletion (type DELETE to confirm).
  - **Admin `/admin`:** read-only, admins only.
- **Return after login:** a safe `?next=` (same-site paths only) takes people back after logging in or signing up. That's how invite links work, and how a push notification's `/alerts/{id}` link works: the push carries no car ID, so the web app finds the car after login.
- **Fixed in the backend:** alert emails linked to `/vehicles/…`, which doesn't exist in the web app. They now link to `/cars/{car}/alerts/{id}`. A test covers both links.
- **Seed:**
  - `web_seed.py` now adds 4 weeks of weekly reports, through the real job. `--weekly` adds them to an existing seed.
  - **Found: the seed's API inherited the real keys from `.env`.** The first seed made 16 real LLM calls ($0.005) and tried 6 emails to `example.com` addresses, all refused by Resend, so none were delivered.
  - The seed, the Playwright API server and the `api-seeded` launch config now force the LLM, Resend, SMTP and VAPID keys empty, like the pytest suite. "Send me a test" in the browser test proves it: it reports both channels "not set up".
- **Gate (local):**
  - **Playwright: 28 passed, twice in a row; 6 skipped by design.** Tests that change shared seeded data run on desktop only. Covered:
    - resolve with feedback (checked in the DB);
    - push link → login → the alert;
    - viewer vs manager in the UI, where the manager joins through a real invite link and the used link is then refused;
    - a scan completing through simulated device uploads (the command rides on the upload's reply; the next upload returns `cmd_result`);
    - settings;
    - the admin page, with non-admins refused.
  - **JS budget:** pass; our own code is 12.5 KB per page at most.
  - **Real push on Wisdom's phone: pending.** It needs this deployed, then the PWA installed on Android Chrome. After that, `tools/push-test/` is deleted.

### Step 5: Demo mode

| File | Purpose |
|---|---|
| `simulator/autocare_sim/demo.py` | Pre-generates **8 weeks** for 3 demo cars (SEED W4): a healthy Corolla, a Camry with a **developing fault** (failing alternator: Watch → Service soon over the weeks), and an RX350 that gets a **pending code**. Stored as compressed batch files (outside the DB, committed only if small; else generated at deploy). |
| `app/jobs/handlers/demo_replay.py` | A daily job (03:00 Lagos, self-scheduling like the weekly report; no cron, ADR-008) feeds the next day's batches through the real gateway with timestamps shifted to today. When the script runs out it loops, resetting the demo cars' history. |
| `python -m app.demo seed` | Creates the demo user and cars and back-fills the last 14 days, so a fresh deploy has a full demo at once. |
| `web/app/demo/` | "Try the demo" on the landing page: no sign-up. A banner says it's simulated and read-only. Write buttons are hidden or disabled. *If Q4 is approved:* "Watch a drive" replays a stored trip in the browser (speed, RPM, coolant moving), with no server process. |

**Gate:**
- pytest: replay is idempotent (running a day twice adds nothing), the time shift is right, and the loop reset works; the demo user can't write.
- The demo link works logged out on desktop Chrome and on a phone.
- The demo holds **only simulated data** (PRD 10).

### Step 6: Slow-network pass, production deploy, walkthrough

- **Performance on a slow network (SEED W3), via Lighthouse mobile with throttling on the overview, alerts and demo pages:**
  - first-load JS ≤ 200 KB gzipped, our own code ≤ 40 KB per page (W3, revised);
  - LCP ≤ 4 s on the "Slow 3G" profile;
  - no layout jumps.
- **Offline:** with the network off, the overview shows the last-seen state, marked "as of 14:32".
- **Production:**
  - Vercel production deploy;
  - Render `CORS_ORIGINS` cleaned (`localhost:3005` removed);
  - email links (`APP_BASE_URL`) point at the web app.
- **Walkthrough:** `docs/plans/phase7-walkthrough.md`, a checklist Wisdom goes through on a phone (sign up, add a car, claim a simulated device, drive, see an alert and the push, resolve it, share, demo logged out). **Signed off by Wisdom.**

**Gate:** the Lighthouse numbers and the offline check are recorded in `docs/reports/phase7_web.md`, and the walkthrough is signed off.

## Expected monthly cost

| Item | Estimate |
|---|---|
| Vercel Hobby (web) | **free** (non-commercial use; fine for an MVP and portfolio. Moving to Pro would be $20/month, only if AutoCare becomes commercial) |
| Render (free, ADR-019) + Neon | $0. Live polling runs only while someone watches a driving car; the demo job wakes the DB once a day (a few CU-minutes) |
| New dependencies (Next.js, React, Tailwind; dev-only: Playwright, Vitest, openapi-typescript) | no bill |
| Domain (Q7, optional) | ~$10–15 a **year**, only if you choose it |

**New monthly bill: none** (unless Q7 is a yes, and that one's yearly).

## Open questions for Wisdom

1. **Web stack:** Next.js (App Router) + TypeScript + Tailwind, no UI component kit, hand-written SVG charts *(recommended: smallest bundle for slow 3G, nothing to pay for)*, or add a kit such as shadcn/ui (more polish, more JS)?
2. **Login in the browser:** a same-origin proxy (Vercel rewrites `/api/*` to the API host (Render since ADR-019)) with the refresh token in an `httpOnly` cookie *(recommended: safest, works on iPhone Safari)*, or tokens in `localStorage` (simpler, but any injected script can steal them)?
3. **Demo freshness:** a daily replay job that moves the pre-generated weeks to "today" *(recommended: always current, one short DB wake a day)*, or a frozen snapshot whose dates go stale?
4. **"Watch a drive" in the demo:** replay a stored trip in the browser so visitors see live status moving *(recommended: it's what impresses in a portfolio, and it costs no server)*, or skip it?
5. **Sharing with someone who has no account:** invite links the owner sends however they like, e.g. WhatsApp *(recommended: no email needed, so it works before a Resend domain)*, or existing accounts only for now?
6. **Admin page:** a small read-only page (LLM spend, notifications sent, device dashboard: last seen, batches per hour, failures, data used), which PRD 9 asks for *(recommended: one screen, data mostly exists)*, or leave it to Phase 9?
7. **A domain:** stay on the free `*.vercel.app` and `*.railway.app` addresses *(recommended for now)*, or buy one (~$10–15 a year)? A domain is what lets Resend email people other than you (alerts to shared users, password-reset emails) and gives the demo a nicer link.

## SEED values to validate

| # | Value | Where | Why unsure |
|---|---|---|---|
| W1 | Status tile thresholds: coolant "high" ≥ 105 °C while driving; battery "low" < 12.2 V parked; charging "low" < 13.2 V at warm idle | `config/web/tiles.yaml` | Automotive judgement; must agree with the Phase 5 indicators and Phase 2 critical thresholds |
| W2 | Live status: poll every 5 s while visible and driving; stop after 10 min; "online" = seen in the last 10 min | `web/` config, `tiles.yaml` | Freshness vs database wake time |
| W3 | Performance budget: first-load JS ≤ 200 KB gz in total and ≤ 40 KB gz of our own code per page (revised 2026-12-18 from 150 KB total: React + Next 16 alone are ~169 KB); LCP ≤ 4 s on Lighthouse "Slow 3G" | `web/scripts/js-budget.mjs`, CI | "Usable on slow 3G" made measurable |
| W4 | Demo cars and story: healthy Corolla; Camry with a failing alternator over 8 weeks; RX350 with a pending code; 14-day back-fill | `simulator/…/demo.py` | What reads well to a visitor |
| W5 | Fleet urgency order: worst open tier, then lowest score, then oldest last-seen | `app/api/fleet.py` | Product judgement |

## New ADRs in this phase

- **ADR-018: Web login through a same-origin proxy with an httpOnly refresh cookie.** Why not `localStorage`, why not cross-site cookies, and how the API keeps its JSON mode.
- **ADR-020: Demo mode by daily time-shifted replay into a read-only account.** Why replay through the real gateway (it exercises the real pipeline), why daily rather than always-on, and how read-only is enforced centrally.
