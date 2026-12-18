# Deploying to Render (ADR-019)

The database stays on Neon; only the API moves. Render's UI labels change now and then;
if a name below doesn't match, look for the nearest equivalent.

## 1. Create the service from the Blueprint

1. render.com → sign in with GitHub → **New → Blueprint** → pick the `autocare` repo.
   Render reads `render.yaml` at the repo root: one free web service `autocare-api`,
   Docker, root `backend/`, region Ohio, health check `/health`.
2. Render asks for each `sync: false` variable. Copy the values from your old Railway
   variables or your local `.env` (don't paste them into chat):

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | Neon's **direct** connection string (same as on Railway) |
   | `JWT_SECRET` | the same secret as Railway, so existing logins stay valid |
   | `CORS_ORIGINS` | `http://localhost:3005` for the push test page (the Vercel URL comes in step 7) |
   | `LLM_MODEL`, `LLM_API_KEY` | as on Railway |
   | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | as on Railway (same keys, or saved browser subscriptions stop working) |
   | `RESEND_API_KEY`, `EMAIL_FROM` | as on Railway |
   | `APP_BASE_URL` | as on Railway for now |

   Leave out `SMTP_*`: the free plan blocks SMTP ports.
3. **Apply**. The first build takes a few minutes. The logs should show the alembic lines,
   then `Uvicorn running on http://0.0.0.0:10000`.

## 2. Checks

```powershell
curl https://autocare-api-ip7s.onrender.com/health/ready
```

`{"status":"ok","checks":{"db":"ok","migrations":"head"}}` means the DB is reachable and
migrated. (Render added the `-ip7s` suffix because the plain name was taken.)

## Good to know

- **Free services sleep after 15 quiet minutes**, and the next request waits about a minute.
  That's expected (ADR-019).
- **Every push to `main` deploys.** A failed migration stops the new deploy; the previous one keeps serving.
- **No shell on free.** Admin flags and fixes go through Neon's SQL Editor, and
  `python -m app.set_password` runs locally against the Neon `DATABASE_URL`.
- **Railway:** nothing to do. The paused project can be deleted whenever you like.
