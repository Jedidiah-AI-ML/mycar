# AutoCare

Early-warning web app for petrol cars, fed by a cellular OBD-II device. Personal MVP and
portfolio project. **Source of truth: [docs/PRD.md](docs/PRD.md).** Decisions are in
[docs/decisions/](docs/decisions/), phase plans in [docs/plans/](docs/plans/).

Status: **Phase 3 (Layer 1 maintenance) done** (2026-11-23): trip distance and summaries, service rules, odometer estimate, km/day, forecasts and the maintenance API, live on Railway + Neon (request list 27/27). Gate reports: `ml/reports/phase3_distance.md`, `ml/reports/phase3_gate.md`. **Phase 2 (simulator + device gateway) done** (2026-11-20). The simulator, device emulation, telemetry schema, device provisioning/claim, ingestion gateway and trip assembly are live on Railway + Neon. The exit gate passed locally (`ml/reports/phase2_gate.md`); the request list (25/25) and the 1 car-day smoke test passed live. **Phase 1 (backend foundation) done**: auth, consents, vehicles, sharing, job queue.

## Run it locally (Windows, PowerShell)

Needs Docker Desktop and [uv](https://docs.astral.sh/uv/).

```powershell
docker compose up -d db                # Postgres on localhost:5433
cd backend
uv sync                                # installs Python 3.12 + dependencies
uv run alembic upgrade head            # create tables (local DB only; see note below)
uv run uvicorn app.main:app --reload   # API on http://localhost:8000  (docs: /docs)
```

Alembic refuses to migrate a non-local database unless `ENVIRONMENT=production` (Railway's
pre-deploy step) or `ALEMBIC_ALLOW_REMOTE=1` is set, so a `.env` pointing at Neon can't be
migrated from a laptop by accident.

The background worker runs inside the API process (ADR-008), so there's nothing else to
start. To run it separately instead, set `WORKER_MODE=standalone` for the API and run
`uv run python -m app.jobs.worker` in a second terminal.

Or everything in containers: `docker compose up --build -d` (db + api).

## Tests

```powershell
docker compose up -d db
cd backend
uv run pytest -q          # 348 tests; creates and drops its own autocare_test database
uv run ruff check .
```

API check (same list as the Restfox collection), against a running API:

```powershell
cd backend
uv run python restfox/phase1_requests.py run http://localhost:8000
```

Restfox: import `backend/restfox/autocare_phase1.postman_collection.json` (Postman format),
set `base` and `run`, and run the requests in order. Each description says the expected
status and which response field to copy into which variable.

## Simulator (Phase 2)

```powershell
cd simulator
uv run pytest -q                       # physics, faults, device emulation (~5 min)
uv run python -c "from autocare_sim.run import simulate; tl = simulate('toyota_corolla_1_8_2009', days=7, seed=1); print(len(tl.trips), 'trips')"
```

With a fault and its ground truth (when it started; when its DTC went pending, then confirmed):

```powershell
uv run python -c "from autocare_sim.run import simulate; from autocare_sim.faults import fault; import json; tl = simulate('toyota_corolla_1_8_2009', days=30, seed=1, faults=[fault('ageing_o2')]); print(json.dumps(tl.ground_truth()['faults'], indent=1))"
```

Nine faults in `simulator/faults/faults.yaml`; when the simulated ECU sets each DTC is in
`simulator/faults/dtc_rules.yaml` (both SEED, ADR-009).

Emulate the Freematics device over Lagos coverage and see the data budget:

```powershell
uv run python -c "from autocare_sim.run import simulate; from autocare_sim.device import Device; from autocare_sim.network import Network; from autocare_sim.outputs.memory import MemorySink; tl = simulate('toyota_corolla_1_8_2009', days=7, seed=1); t = tl.trips; net = Network.lagos(int(t[0].t_ms[0]), int(t[-1].t_ms[-1]) + 3*86400000, seed=1); r = Device('FM1-0001', tl, seed=1, network=net, sink=MemorySink()).run(); print(len(r.produced), 'batches;', r.budget())"
```

Device settings (poll rates, batching, outages, HTTPS overhead) are SEED values in
`simulator/config/device.yaml`; `autocare_sim/outputs/freematics.py` posts to a real
gateway once step 8 exists.

Five car profiles in `simulator/profiles/` (SEED values for Wisdom to validate); drive
cycles and the Lagos schedule in `simulator/profiles/cycles.yaml`; numbers measured from
real datasets in `simulator/profiles/calibration.yaml` (written by `ml/notebooks/01_...`).

## Phase 2 exit gate and smoke test

```powershell
docker compose up -d db
cd simulator
uv run python ../scripts/phase2_gate.py      # 7 days x 5 cars over HTTP, local only (~8 min)
```

It builds a throwaway `autocare_gate` database, starts its own API on port 8010, streams
a simulated week through the real endpoints, replays it shuffled, and writes
`ml/reports/phase2_gate.md`.

Device endpoints and a 1 car-day smoke test against a deployment need an admin account
(register, then `UPDATE users SET is_admin = true WHERE email = '...'` in the database):

```powershell
$env:AUTOCARE_ADMIN_EMAIL = "you@example.com"; $env:AUTOCARE_ADMIN_PASSWORD = "..."
cd backend; uv run python restfox/phase2_requests.py run https://autocare-api-ip7s.onrender.com
cd ..\simulator; uv run python ../scripts/phase2_smoke.py https://autocare-api-ip7s.onrender.com --cleanup
```

Restfox: import `backend/restfox/autocare_phase2.postman_collection.json`.

Phase 3 (maintenance) request list, no admin needed:

```powershell
cd backend; uv run python restfox/phase3_requests.py run https://autocare-api-ip7s.onrender.com
```

## Layout

```
backend/
  app/
    api/        health, auth, account (/me), vehicles, access (sharing), admin, devices
    gateway/    device contract, signal catalogue, device auth, capabilities, adapters,
                ingestion store (POST /ingest/{device_type}/batches and /critical)
    core/       config, security (passwords, tokens), JSON logging
    db/         engine/session, base, alembic migrations
    models/     SQLAlchemy models
    schemas/    Pydantic request/response models
    services/   consents, audit trail, VIN checks
    jobs/       enqueue(), worker (embedded in the API), handlers incl. trip.assemble,
                pipeline stages (ADR-004, ADR-008)
    config/     consents.yaml (SEED - validate)
  tests/
  restfox/      Phase 1 request list + Postman/Restfox export
docs/           PRD, ADRs, plans, cost, deploy guide
ml/data_cards/  dataset documentation (data itself lives in DATASETS_DIR, never in git)
```

## Deploying

Hosting: Render free web service + Neon (ADR-019), see [docs/deploy-render.md](docs/deploy-render.md). Earlier Railway setup: [docs/deploy-railway.md](docs/deploy-railway.md). Expected cost: [docs/cost.md](docs/cost.md).
