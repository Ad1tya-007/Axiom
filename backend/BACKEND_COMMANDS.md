# Backend commands

Commands used to install, run, and test the backend through the schema and health probe. Run them from the repository root unless a block says otherwise. No API keys are required. The default database URL is `postgresql+asyncpg://axiom:axiom@localhost:5432/axiom`.

## Required check

This is the backend check. It installs the package, starts Postgres, applies the migration, and runs the test suite.

```bash
python3.12 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -e "backend[dev]"
make db
cd backend
alembic upgrade head
pytest -q
```

`make db` runs `docker compose up -d postgres` and waits until the `postgres` service is healthy. `pytest` includes the unit tests and `tests/integration/test_migration.py`. The integration test applies `alembic upgrade head` again, which is safe once the first upgrade has succeeded.

`alembic check` compares the models with the database after that upgrade. It is part of the same check:

```bash
cd backend
alembic check
```

## Health

With the virtualenv active and Postgres already healthy:

```bash
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
curl -sS http://127.0.0.1:8000/health
```

Expect `{"status":"ok","demoMode":true,"database":"up"}` when `AXIOM_DEMO_MODE` is unset or `true`.

Stop Postgres, request health again, then start Postgres:

```bash
docker compose stop postgres
curl -sS -o /tmp/health.json -w '%{http_code}\n' http://127.0.0.1:8000/health
docker compose start postgres
```

Expect HTTP 503 and `"database":"down"` in `/tmp/health.json`. After `docker compose start postgres`, `/health` returns `"database":"up"` again.

Demo and live flags, each in its own server process:

```bash
AXIOM_DEMO_MODE=true uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

```bash
AXIOM_DEMO_MODE=false LLM_API_KEY=test-not-real SEARCH_API_KEY=test-not-real \
  LLM_PROVIDER=fixture SEARCH_PROVIDER=fixture LLM_MODEL=fixture \
  uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

The first returns `"demoMode":true`. The second returns `"demoMode":false`. An empty environment and no `.env` file also returns `"demoMode":true`.

## Postgres and psql

These are the Compose commands used while bringing the database up. `make db` is the one the required check calls.

```bash
docker compose up -d postgres
docker compose ps
docker compose exec postgres pg_isready -U axiom -d axiom
docker compose restart postgres
docker volume ls
docker compose exec postgres psql -U axiom -d axiom -c '\dt'
```

`pg_isready` should report that it is accepting connections. `docker volume ls` includes `axiom_pg`. After `alembic upgrade head`, `\dt` lists `research_runs`, `research_tasks`, `sources`, `evidence`, `execution_events`, `approvals`, `reports`, `evaluation_results`, `tool_calls`, and `alembic_version`.

A duplicate `(run_id, sequence)` is rejected. The migration test already covers this. The manual form is:

```bash
docker compose exec postgres psql -U axiom -d axiom -c "INSERT INTO research_runs (id, question, status, configuration, schema_version, created_at, updated_at, current_phase, iteration_count, tool_call_count, version) VALUES ('00000000-0000-0000-0000-000000000001', 'q', 'CREATED', '{}', 1, now(), now(), 'Queued', 0, 0, 1);"
docker compose exec postgres psql -U axiom -d axiom -c "INSERT INTO execution_events (id, run_id, sequence, event_type, timestamp, payload) VALUES ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-000000000001', 1, 'run.created', now(), '{}');"
docker compose exec postgres psql -U axiom -d axiom -c "INSERT INTO execution_events (id, run_id, sequence, event_type, timestamp, payload) VALUES ('00000000-0000-0000-0000-0000000000a2', '00000000-0000-0000-0000-000000000001', 1, 'run.created', now(), '{}');"
docker compose exec postgres psql -U axiom -d axiom -c "DELETE FROM execution_events WHERE run_id = '00000000-0000-0000-0000-000000000001'; DELETE FROM research_runs WHERE id = '00000000-0000-0000-0000-000000000001';"
```

The second event insert fails on `ix_execution_events_run_id_sequence`. The last statement removes the throwaway run.
