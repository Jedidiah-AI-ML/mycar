# Deploying the web app to Vercel (Phase 7)

Free Hobby plan; no monthly bill. The API stays on Render (ADR-019).

1. vercel.com → sign in with GitHub → **Add New → Project** → import the `autocare` repo.
2. **Root Directory:** `web`. Framework: Next.js (detected).
3. **Environment Variables:** `API_ORIGIN` = `https://autocare-api-ip7s.onrender.com`
   (for Production and Preview). No secrets live in the web app.
4. **Deploy.** Every push then gets a preview URL; `main` becomes production.

Check: open the Vercel URL, create an account, see the empty garage, reload (still signed
in), log out. The first request after 15 quiet minutes shows "Waking up the server" for up
to a minute: that's Render's free plan, not a bug.

Not needed: CORS on Render. The browser calls the Vercel domain, which proxies to Render.
