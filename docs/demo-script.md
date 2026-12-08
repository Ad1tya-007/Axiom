# Demo script

These are the clicks and curls already exercised against the API and the UI. Demo mode stays on. No API keys are required.

Start Postgres, the API, and the worker, then the UI:

```bash
cp .env.example .env
make db
cd backend
source .venv/bin/activate
alembic upgrade head
```

From the repository root, in two shells with that virtualenv:

```bash
make api
make worker
```

`make db` starts only Postgres. `docker compose up -d` also starts an API and a worker from the image, and that API binds port 8000, same as `make api`. Use one API, not both. If `GET /health` on the image API reports `"database": "down"`, stop the compose `api` and `worker` services and use the host `make api` and `make worker` above. Postgres stays up.

```bash
cd frontend
npm install
npm run dev
```

`GET /health` with the example env:

```bash
curl -sS http://127.0.0.1:8000/health
```

Expect `"demoMode": true` and `"provider": "demo"`.

## A normal run

Open `http://localhost:3000/`. The sidebar shows Demo mode and simulated providers.

In the composer, enter:

```text
How does Postgres replay a WAL record after a crash?
```

Leave depth Standard, set sources to Primary literature, leave budget Standard (30 calls), and start research. The browser lands on `/runs/<uuid>`. The header shows the question, a Queued or Running badge, and `Standard · Primary literature · 30 calls`. There is no Local preview banner.

The same create call:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs \
  -H 'content-type: application/json' \
  -d '{"question":"How does Postgres replay a WAL record after a crash?","config":{"depth":"standard","sources":"primary","budget":"standard"}}'
```

That returns `201` and a UUID. The graph replaces the sample graph with nodes from `GET /api/runs/<uuid>/graph`.

## Pause and resume

While the badge is Running, click Pause. The badge becomes Paused. Click Resume. The badge becomes Running. Pause is not offered while the run is synthesizing. A standard demo run can leave Running in a fraction of a second, so click Pause as soon as the badge says Running.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs/$ID/pause
curl -sS -X POST http://127.0.0.1:8000/api/runs/$ID/resume
```

## Approval

Wait until the badge is Awaiting review. The card lists the outline from the API. Click Approve synthesis. The badge returns to Running while the report is written, then Completed.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs/$ID/approve \
  -H 'content-type: application/json' \
  -d '{"note":""}'
```

## Markdown download

Open the report. The pill does not say Sample report. A citation chip opens a drawer with the source title, publisher, retrieved time, and excerpt. Download Markdown. The file is `axiom-<uuid>.md` and starts with the report title.

```bash
curl -sS -D - -o /tmp/axiom-report.md http://127.0.0.1:8000/api/runs/$ID/report/download
```

The status is 200 and the content type is `text/markdown`.

## Cancel

Start a second run and click Cancel. The badge is Cancelled. Pause and Resume are disabled. On `/runs`, the Cancelled filter lists that run.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/runs/$ID/cancel
```

## Crash test and restart

`checkpoint` kills the worker after a completed task and a checkpoint exist, then starts a worker again. Completed task output is kept. External tools are at least once: a crash between tool return and commit can repeat a search or fetch, and the stored row stays one.

```bash
cd backend
python -m app.cli crash-test --run-id "$ID" --after checkpoint
```

The command exits 0 when the completed outputs survive and the run later reaches a terminal status. Restart the worker with `make worker` if you stopped it. A completed task is not run again.

## Evaluations before a suite

Open `http://localhost:3000/evaluations` on a database where no suite has been scored. Metrics show `—`, benchmarks say Not run, and the page does not show the old sample numerators 17, 128, 96, and 17.

```bash
curl -sS http://127.0.0.1:8000/api/evaluations/results
```
