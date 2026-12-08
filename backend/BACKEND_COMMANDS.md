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

## API and worker

`make api` and `make worker` use the host virtualenv. The Compose `api` and `worker` services use `backend/Dockerfile` (Python 3.12, non-root user) and `DATABASE_URL=postgresql+asyncpg://axiom:axiom@postgres:5432/axiom`. Demo mode stays on. Local checks use uvicorn on the host, not the image.

```bash
make db
cd backend && alembic upgrade head
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

In a second shell, with the same virtualenv:

```bash
source backend/.venv/bin/activate
python -m app.worker
```

Create a run. The response is `201` with `backendStatus` `CREATED`. The API does not plan inline.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs \
  -H 'content-type: application/json' \
  -d '{"question":"How does Postgres replay a WAL record after a crash?","config":{"depth":"survey","sources":"primary","budget":"tight"}}'
```

Poll the run the worker claimed:

```bash
curl -sS http://127.0.0.1:8000/api/runs/$ID
curl -sS http://127.0.0.1:8000/api/runs/$ID/graph
curl -sS 'http://127.0.0.1:8000/api/runs?limit=1'
```

After the worker claims the run, the detail shows `backendStatus` `RUNNING`, `status` `running`, `phase` `Research`, `startedAt` set, and `durationMs` null. The graph has 6 nodes. The worker then schedules ready research tasks, up to three at a time, and runs the citation critic. After the critic it stops at `WAITING_APPROVAL`. `POST` with `{"question":""}` returns `422`. `GET /api/runs/not-a-uuid` returns `404`.

`make api` is the same uvicorn command. `make worker` runs `PYTHONPATH=backend python -m app.worker`. The worker polls once a second: it plans a created run, schedules ready research tasks (up to three at a time), then runs the citation critic and waits for approval.

## Approval

The worker inserts one pending approval and does not synthesize. Restarting it does not insert a second pending row. `GET /api/runs/$ID` includes `approval` with `status`, `note`, `unresolved`, and a proposed `outline`. `hasReport` stays false.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs/$ID/approve \
  -H 'content-type: application/json' \
  -d '{"note":"ok"}'
```

Expect `backendStatus` `SYNTHESIZING` only after that call. Before it, the run is `awaiting_review` / `Awaiting approval`, the critic node is `waiting_approval`, and synthesis output is null.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs/$ID/revise \
  -H 'content-type: application/json' \
  -d '{"note":"Fetch the primary note that defines the replay bound."}'
```

Expect `200`, `backendStatus` `RUNNING`, and one new research task. A second revise returns `409`. Approve on a `RUNNING` run returns `409`.

## Report

After approve, the worker writes the report and the run becomes `COMPLETED`. `hasReport` is true. `durationMs` is `completedAt` minus `startedAt`. A run that has not been approved returns `404` on the report route.

```bash
curl -sS http://127.0.0.1:8000/api/runs/$ID/report
curl -sS -D - -o /tmp/axiom-report.md http://127.0.0.1:8000/api/runs/$ID/report/download
```

The download status is 200, the content type is `text/markdown`, and the filename is `axiom-<run_id>.md`.

## Live providers

Demo mode stays the default, and the suite does not call a provider host. The implemented live pair is `LLM_PROVIDER=openai` and `SEARCH_PROVIDER=tavily`. The orchestrator calls the provider interface and does not branch on the vendor.

```bash
cd backend && pytest tests/integration/test_live_smoke.py -q
```

That command skips the network smoke and exits 0 while `AXIOM_LIVE_SMOKE` is unset. To run it, export `LLM_API_KEY`, `SEARCH_API_KEY`, `LLM_MODEL`, `AXIOM_DEMO_MODE=false`, and `AXIOM_LIVE_SMOKE=1` for that one command.

## Crash test

Developer command. It is not a button in the product UI.

```bash
cd backend
python -m app.cli crash-test --help
```

The help names `checkpoint` and `tool-return`. A repeated external call is expected for `tool-return`: a search or fetch can run twice if the process dies after the tool returns and before the commit, while the stored row stays one. The calculator has no external side effect.

## Evaluations

The suite is twenty fixed questions, `b01` through `b20`, version `axiom-rubric-1`. Demo mode stays the default. The worker runs each question as a normal research run. Approval is automatic only when the body sets `autoApprove` to true, and that choice is stored on the run configuration.

Before any suite run:

```bash
curl -sS http://127.0.0.1:8000/api/evaluations/results
```

Every benchmark is `not_run`, completion's denominator is `0`, and `history` and `recovery` are empty arrays.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/evaluations/run \
  -H 'content-type: application/json' \
  -d '{"questionIds":["b01"],"autoApprove":true}'
```

That returns `202` with `suiteVersion` and `runIds`. After the worker finishes the run, `GET /api/evaluations/results` scores `b01` and leaves `b02` as `not_run`. The completion denominator is the number of scored questions, not 20. The cost hint says `token estimate, not provider cost` when the run has no provider cost. `GET /api/evaluations/results?questionId=b01` returns the stored rows, including the rubric. `GET /api/evaluations/export` returns those rows as JSON Lines.

A fault fires once on the first research task:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/evaluations/run \
  -H 'content-type: application/json' \
  -d '{"questionIds":["b01"],"autoApprove":true,"fault":"timeout"}'
curl -sS http://127.0.0.1:8000/api/evaluations/results
```

`recovery` then contains a `Timeout` bar. It does not contain a `Worker crash` bar until that fault has been run. `b01.recovery` is `Timeout`. A question that was not given a fault keeps `recovery` as `—`.

## Traces

Spans are JSON lines in `traces/<run_id>.jsonl` under the working directory when `OTEL_EXPORTER_OTLP_ENDPOINT` is empty. When that variable is set, the same spans are also posted to its `/v1/traces` path. Keys that match `api_key`, `authorization`, `token`, or `secret` are hashed before the line is written.

```bash
cd backend
python -m app.cli traces --run-id <uuid>
```

The lines are in timestamp order and include the span name, `duration_ms`, `status`, and `error_class`. `GET /api/runs/<id>` includes `metrics`. In demo mode `promptTokens`, `completionTokens`, and `costEstimate` are null and `costLabel` is `unavailable`.

## Demo script

The clicks and curls for a survey-style run, approval, crash-test, restart, and Markdown download are in [docs/demo-script.md](../docs/demo-script.md). `docker compose up -d` starts Postgres, the API, and the worker. If that API reports `"database": "down"`, stop the compose `api` and `worker` services and use `make db`, `make api`, and `make worker` instead. Leaving demo mode, the live health check, and what must not be committed are in the README section "Leaving demo mode".
