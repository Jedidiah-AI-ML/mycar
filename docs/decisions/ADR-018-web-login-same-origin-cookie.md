# ADR-018: Web login through a same-origin proxy with an httpOnly refresh cookie

- **Status:** Accepted (Phase 7, decision Q2, 2026-12-15)
- **Date:** 2026-12-15

## Context

The web app (Next.js on Vercel) and the API (FastAPI on Railway) live on different sites. The API gives a short-lived access token (30 min) and a long-lived refresh token (30 days, rotated on every use, reuse ends every session). The browser has to keep the refresh token somewhere between visits.

- **`localStorage`** is easy, but any script that ends up running in the page (a bad dependency, an injection bug) can read and send it away.
- **A cookie set by the API's own domain** would be a third-party cookie from the web app's point of view. Safari blocks those, and Chrome is moving the same way.

## Decision

1. **Same origin through a rewrite.** The web app forwards `/api/*` to the API (Vercel rewrites). The browser only ever talks to the web app's own domain, so cookies are first-party and the app itself needs no CORS.
2. **The refresh token lives in an `httpOnly` cookie** (`ac_refresh`):
   - `Secure` and `SameSite=Lax`;
   - `Path=/api/auth`, so it's sent only to the login endpoints;
   - expires with the token (30 days).

   JavaScript can't read it. **The access token stays in memory**, and the app renews it silently with `/api/auth/refresh` when it expires or the page reloads.
3. **The web app marks its requests with `X-AutoCare-Client: web`.** Only then does the API set, read or clear the cookie (and leave the token out of the JSON body). The header is also the defence against cross-site forgery: another site can't add a custom header without a CORS preflight, which the API refuses for origins it doesn't know. `SameSite=Lax` is a second layer.
4. **JSON mode is unchanged** for Restfox, scripts and a future mobile client: the refresh token is in the body, both ways.
5. **Settings:** `REFRESH_COOKIE_NAME`, `REFRESH_COOKIE_PATH` (as the browser sees it) and `REFRESH_COOKIE_SECURE` (browsers accept `Secure` cookies on `http://localhost`, so it stays on in development).

## Why

- A stolen access token is worth at most 30 minutes; the token that's worth 30 days is out of reach of page scripts.
- First-party cookies work on iPhone Safari, which matters because the PWA is how iPhone users get push (PRD 5).
- Nothing in the API's security model changes: rotation, reuse detection and revocation work the same in both modes (tested in `tests/test_auth_cookie.py`).

## Consequences

- **The web app must call the API through `/api/*`, never Railway's address directly,** or the cookie won't be sent.
- **Every API call makes one extra hop** (browser → Vercel → Railway). It costs some latency, which step 6 measures on a slow network.
- **`CORS_ORIGINS` only matters for tools** (like the push test page), not for the web app.
- **Logging out clears the cookie and revokes the token.** "Log out everywhere" is still the existing revoke-all on reuse, or `python -m app.set_password`.
