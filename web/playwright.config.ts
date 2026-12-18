import { defineConfig, devices } from "@playwright/test";

// Runs against the local stack: FastAPI on the local Docker Postgres (never Neon) and the
// production build of the web app proxying /api to it. Start the DB first:
//   docker compose up -d db
const API_PORT = 8014;
const WEB_PORT = 3010;

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  retries: 0,
  use: { baseURL: `http://localhost:${WEB_PORT}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: `uv run uvicorn app.main:app --port ${API_PORT}`,
      cwd: "../backend",
      env: { DATABASE_URL: "postgresql+asyncpg://autocare:autocare@localhost:5433/autocare" },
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
