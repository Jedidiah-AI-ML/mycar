# AutoCare web app (Phase 7)

Next.js PWA. The browser only talks to this app; `/api/*` is proxied to the FastAPI backend
(`API_ORIGIN`), so the login cookie is first-party (ADR-018).

```powershell
cd C:\Users\Godswisdom\mycar\web
npm install
$env:API_ORIGIN = "http://localhost:8014"; npm run dev    # http://localhost:3010
```

Checks (the step 2 gate):

```powershell
npm run lint; npm run typecheck; npm test        # ESLint, TypeScript, Vitest
npm run build; npm run budget                    # first-load JS caps (SEED W3)
npm run e2e                                      # Playwright; needs: docker compose up -d db
```

After an API change, refresh the types: export `openapi.json` from the backend, then
`npm run gen:api`.

```powershell
cd ..\backend; uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1))" > ..\web\openapi.json; cd ..\web; npm run gen:api
```
