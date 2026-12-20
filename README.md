# Axiom

Durable research engine. Research that survives failure.

Live deployment: [https://use-axiom.vercel.app/](https://use-axiom.vercel.app/)

Axiom plans a question, gathers evidence, checks citations, and writes a report. A person approves the evidence before synthesis. The run is stored in Postgres, so a worker can restart without throwing away completed tasks.

## Architecture

The UI is a Next.js app. It talks to a FastAPI process. A separate worker plans the run, schedules research, runs the critic, and writes the report after approval. The tool gateway is the only path that executes a tool. Evaluation runs use the same orchestrator.

```mermaid
flowchart LR
  UI[Next.js UI] --> API[FastAPI]
  API --> PG[(Postgres)]
  Worker[Worker] --> PG
  Worker --> Supervisor
  Worker --> Researcher
  Worker --> Critic
  Worker --> Synthesizer
  Researcher --> Gateway[Tool gateway]
  Gateway --> PG
  Eval[Evaluation runner] --> API
```

A normal run moves through these states. Pause, failure, and cancel can leave the path early.

```mermaid
flowchart LR
  CREATED --> PLANNING --> RUNNING
  RUNNING --> PAUSED
  PAUSED --> RUNNING
  RUNNING --> WAITING_APPROVAL --> SYNTHESIZING --> COMPLETED
  RUNNING --> FAILED
  RUNNING --> CANCELLED
```

## Setup

Copy the example environment and start Postgres, the API, and the worker. No API keys are required. Demo mode is the default.

```bash
cp .env.example .env
docker compose up -d
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
```

From the repository root, with that virtualenv still active:

```bash
make api
```

In a second shell with the same virtualenv:

```bash
make worker
```

The UI:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`. The API is `http://127.0.0.1:8000`. `GET /health` reports `demoMode: true` and `provider: "demo"` when `.env.example` is used unchanged.

`docker compose up -d` builds the API and worker from `backend/Dockerfile`. The host `make api` and `make worker` targets use the virtualenv instead of the image. More commands are in [backend/BACKEND_COMMANDS.md](backend/BACKEND_COMMANDS.md). The click-through is [docs/demo-script.md](docs/demo-script.md).

## Demo mode and live mode

Demo mode is on unless `AXIOM_DEMO_MODE=false` and both `LLM_API_KEY` and `SEARCH_API_KEY` are set. Demo runs are simulated. Search hits and page text come from fixtures, and the UI keeps the demo chip while `/health` says `demoMode` is true.

Live mode uses one model vendor and one search vendor: `LLM_PROVIDER=openai` and `SEARCH_PROVIDER=tavily`. The orchestrator calls the provider interface and does not branch on the vendor. `pytest tests/integration/test_live_smoke.py -q` skips the network check unless `AXIOM_LIVE_SMOKE=1`.

## Leaving demo mode

Set these on the host that runs the API and the worker. Keep them out of the repository.

```bash
AXIOM_DEMO_MODE=false
LLM_PROVIDER=openai
LLM_API_KEY=...
LLM_MODEL=...
SEARCH_PROVIDER=tavily
SEARCH_API_KEY=...
```

Demo mode stays on if either key is missing, even when `AXIOM_DEMO_MODE=false`.

Confirm live mode with the same health check:

```bash
curl -sS http://127.0.0.1:8000/health
```

Expect `"demoMode": false` and `"provider": "openai+tavily"`.

With those keys in the environment for that one command, re-run the live smoke test from `backend/`:

```bash
AXIOM_LIVE_SMOKE=1 AXIOM_DEMO_MODE=false pytest tests/integration/test_live_smoke.py -q
```

The test skips when `AXIOM_LIVE_SMOKE` is unset. Do not put the keys in the command line of a committed file, and do not commit them.

The frontend is a Next.js app deployed on Vercel at [https://use-axiom.vercel.app/](https://use-axiom.vercel.app/). Configure both `BACKEND_API_BASE` (server-side origin used by the same-origin `/api/*` proxy) and `NEXT_PUBLIC_API_BASE` (public API origin used directly for ticketed SSE streams) to point to the public API origin.

## Authentication & RBAC

- **Public routes:** `/` (editorial homepage), `/login`, `/signup`, `/forgot-password`, `/reset-password`.
- **Authenticated workspace routes:** `/research` (research composer & recent runs), `/runs`, `/runs/[id]`, `/runs/[id]/report`, `/settings` (account details & password change).
- **Administrator-only routes:** `/evaluations` and `/api/evaluations/*` return HTTP `403` for standard `user` accounts and are hidden from non-admin navigation.
- **Sessions & SSE:** Browser requests go through the same-origin Next.js proxy (`/api/[...path]` and `/api/health`) using an `HttpOnly`, `SameSite=Lax` session cookie (`axiom_session`). Long-lived SSE streams (`/api/runs/{id}/events`) mint a single-use 30-second ticket via `POST /api/runs/{id}/events-ticket` and connect directly to the API origin.
- **Admin bootstrap:** Set `ADMIN_SEED_EMAIL` and `ADMIN_SEED_PASSWORD` in your local `.env` or deployment environment variables (never commit credentials) or run `python -m app.cli seed-admin` from `backend/`. Google OAuth (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`) and password reset email delivery (`RESEND_API_KEY` + `EMAIL_FROM` or SMTP settings) are optional and configured via environment variables documented in `.env.example`.

Run the API, the worker, and Postgres on a host that can keep all three up. `docker compose up -d` builds the API and worker images and starts Postgres. The host path in [docs/demo-script.md](docs/demo-script.md) is `make db`, `alembic upgrade head`, `make api`, and `make worker`. Copy the variables from `.env.example` onto that host: `DATABASE_URL`, `AXIOM_DEMO_MODE`, the provider names, both API keys, and `LLM_MODEL`. Leave `OTEL_EXPORTER_OTLP_ENDPOINT` empty unless a collector is configured.

Do not commit `.env`, API keys, or `traces/`. Those paths are gitignored.

## Recovery

LangGraph checkpoints record scheduler position. The application tables are the source of truth for task outputs. On startup the worker reloads a checkpoint and does not rerun a task that is already completed.

External tools are at least once. The duplicate-call window is the crash between tool return and commit: the tool function has returned, and the process dies before the transaction that stores the result finishes. A search or fetch can have happened twice. The idempotency key collapses the stored result to one row. The calculator has no external side effect.

```bash
cd backend
python -m app.cli crash-test --help
python -m app.cli crash-test --run-id <uuid> --after checkpoint
python -m app.cli crash-test --run-id <uuid> --after tool-return
```

`checkpoint` exits 0 when completed outputs survive and the run later reaches a terminal status. `tool-return` exits 0 when the stdout contains `external_calls=2` and `stored_rows=1`.

## Evaluation

The suite is twenty fixed questions, `b01` through `b20`, four in each of Technical, Factual, Science, History, and Current. The suite version is `axiom-rubric-1`.

| Metric | Numerator | Denominator |
| --- | --- | --- |
| Task completion | Evaluation runs that completed | Evaluation runs that reached a terminal status. Not-run questions are outside it. |
| Citation precision | Cited claims that pass the validator | Cited claims checked |
| Evidence coverage | Required facts supported by accepted evidence | Required facts in scored questions |
| Recovery success | Injected-fault runs that reached `COMPLETED`, `FAILED`, or `CANCELLED` | Injected-fault runs that have started. A run left `RUNNING` is not recovered. |

Completion, citation precision, evidence coverage, and citation completeness are deterministic. They are computed from stored evidence and the citation validator. A judge record, when stored, includes the model name, prompt version, and rubric version. Recovery bars appear only for fault classes that have been run. Cost is a token estimate, not a provider cost, when the run has no provider cost. Demo mode supplies no provider cost.

```bash
curl -sS http://127.0.0.1:8000/api/evaluations/results
curl -sS http://127.0.0.1:8000/api/evaluations/export
curl -sS "http://127.0.0.1:8000/api/evaluations/results?questionId=b01"
```

The export is JSON Lines. A question that has not been run stays `not_run`. The click-through for a normal run, approval, crash-test, restart, and Markdown download is [docs/demo-script.md](docs/demo-script.md).

## Known limitations

- External tools are at least once, not exactly once.
- One live vendor pair: OpenAI and Tavily.
- The default wall clock is 10 minutes.
