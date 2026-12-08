# Axiom

Durable research engine. Research that survives failure.

This repository currently contains the frontend workspace only. It is a fixture UI: four screens, sample runs, and local preview state. There is no API, database, or model provider yet.

```bash
cd frontend
npm install
npm run dev
```

See [frontend/README.md](frontend/README.md) for the design system, fixture mode, and the seam a later API should use.

## Backend

No API keys are required. Demo mode is the default. The commands below match [backend/BACKEND_COMMANDS.md](backend/BACKEND_COMMANDS.md).

```bash
python3.12 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -e "backend[dev]"
make db
cd backend && alembic upgrade head && pytest -q && cd ..
make api
```

`make api` serves `http://127.0.0.1:8000`. In a second shell with the same virtualenv, `make worker` plans a created run, schedules ready research tasks (up to three at a time), then runs the citation critic and stops for approval. `POST /api/runs/{id}/approve` lets the worker write the report. `POST /api/runs/{id}/revise` sends one research task back. Download a finished report with `GET /api/runs/{id}/report/download`. The crash-test command is `cd backend && python -m app.cli crash-test --help`. Live mode, still off by default, is `LLM_PROVIDER=openai` and `SEARCH_PROVIDER=tavily`; `cd backend && pytest tests/integration/test_live_smoke.py -q` skips the network check unless `AXIOM_LIVE_SMOKE=1`. Evaluations are `POST /api/evaluations/run` and `GET /api/evaluations/results`. A suite body may set `fault` to `timeout`, `worker_crash`, `malformed_output`, `rate_limit`, or `database_interrupt`. Span lines for one run are `cd backend && python -m app.cli traces --run-id <uuid>`. Postgres in Docker is `make db`. The Compose `api` and `worker` services use `backend/Dockerfile` when you start them with Docker; the Make targets above use the host virtualenv.
