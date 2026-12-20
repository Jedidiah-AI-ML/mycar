import { defineConfig, devices } from "@playwright/test";

// Runs against the local stack: FastAPI on the seeded `autocare_web` database (never Neon;
// build it once with scripts/web_seed.py) and the
// production build of the web app proxying /api to it. Start the DB first:
//   docker compose up -d db
const API_PORT = 8014;
const WEB_PORT = 3010;

// E2E_BASE_URL=https://... runs the same tests against a deployed app (no local servers).
const REMOTE = process.env.E2E_BASE_URL;

export default defineConfig({
  testDir: "tests/e2e",
  retries: 0,
  // Live: one at a time. Render's free plan has 0.1 CPU and each password hash takes ~2.5 s.
  workers: REMOTE ? 1 : undefined,
  expect: { timeout: REMOTE ? 30_000 : 5_000 },
  timeout: REMOTE ? 180_000 : 60_000, // a sleeping Render API takes ~1 min to wake
  use: { baseURL: REMOTE ?? `http://localhost:${WEB_PORT}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: REMOTE ? [] : [
    {
      command: `uv run uvicorn app.main:app --port ${API_PORT}`,
      cwd: "../backend",
      env: {
        DATABASE_URL: "postgresql+asyncpg://autocare:autocare@127.0.0.1:5433/autocare_web",
        // Never a paid LLM call, email or push from browser tests (these override .env).
        LLM_API_KEY: "",
        RESEND_API_KEY: "",
        SMTP_PASSWORD: "",
        VAPID_PRIVATE_KEY: "",
      },
      url: `http://localhost:${API_PORT}/health/ready`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `npm run build && npx next start --port ${WEB_PORT}`,
      env: { API_ORIGIN: `http://localhost:${API_PORT}` },
      url: `http://localhost:${WEB_PORT}/`,
      reuseExistingServer: !process.env.CI,
      timeout: 300_000,
    },
  ],
});
