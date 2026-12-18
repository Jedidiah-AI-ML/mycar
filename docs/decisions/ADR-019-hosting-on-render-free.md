# ADR-019: Host the API on Render's free web service

- **Status:** Accepted (2026-12-18, Wisdom: Railway trial ended and the account was paused; move to Render)
- **Date:** 2026-12-18
- **Amends:** ADR-008 (the Render notes there are now the plan). Database unchanged (Neon, ADR-005).

## Context

Railway paused the account when its 30-day trial ended, right after Phase 7 step 1 deployed. ADR-008 already shaped the backend for Render: there's one service, the worker is embedded, and the database can sleep. Render's free web service (render.com/docs/free, checked 2026-12-18):

- spins down after **15 min without inbound HTTP**, and a cold start takes **about a minute**;
- gets **750 instance-hours a month** per workspace, enough for one service running all month. Going over suspends every free service until the next month;
- has **no pre-deploy command** (paid plans only), no shell and no persistent disk;
- **blocks outbound SMTP** (ports 25, 465 and 587);
- may be restarted at any time.

## Decision

1. **One free Docker web service from `render.yaml`** (a Blueprint), with root `backend/`, health check `/health`, auto-deploy on every push to `main`.
2. **Migrations run at container start** (`MIGRATE_ON_START=true` in the Dockerfile CMD). `alembic upgrade head` does nothing when already at head. If it fails, the container exits, the new deploy never goes live and the previous one keeps serving, which is the same guarantee Railway's pre-deploy step gave. Tested locally with a good and a bad database.
3. **Email goes through Resend only** (`EMAIL_PROVIDER=resend`). It's HTTPS, so the SMTP block doesn't matter; the SMTP code stays for self-hosting.
4. **Region Ohio**, next to the Neon database (`us-east-2`). Each request runs several queries, so one ocean crossing per request (user to API) beats one per query (API in Frankfurt to DB in Ohio). If Neon is ever recreated in Frankfurt (ADR-005, open), move both.
5. **Nothing kept on local disk or in memory that matters.** Already true: the job queue is in Postgres. The in-memory rate limits (demo sessions, test notification) reset on restart, which is acceptable.

## Consequences

- **Cost stays $0** (Railway was heading to $5/month). Neon and Vercel are unchanged.
- **Cold starts:** the first request after 15 quiet minutes waits about a minute, plus Neon's wake-up.
  - Devices buffer and retry (store-and-forward), so uploads aren't lost.
  - The web app must show a "waking up" state and retry. The Vercel proxy may time out before a cold start finishes; step 4 handles this and step 6 measures it.
- **Scheduled jobs wait for a wake-up** while the service is asleep:
  - A trip's timeout close (due 15 min after the last upload) races the spin-down, so it may run on the next request instead.
  - The daily demo refresh (step 5) and the weekly report run late if nobody visits.

  No safety alert depends on this: they're raised during ingest, which is an inbound request. Option, not done: a free external ping to `/health` every ~10 min keeps the service awake (about 744 h a month, inside the 750) without waking Neon.
- **Railway files kept but unused** (`railway.toml`, `docs/deploy-railway.md`) in case of a return; `docs/deploy-render.md` is the current guide.
