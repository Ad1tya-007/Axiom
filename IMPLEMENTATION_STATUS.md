# Implementation status

Step 4 is in place: Alembic revision `0001_initial` creates the normalized tables, foreign keys, and uniqueness rules. `GET /health` runs `SELECT 1` and reports `database: "up"`, or HTTP 503 with `database: "down"` when Postgres is unreachable. Nothing past that step is built.

## Checklist

- [x] Step 1 — Scaffold the backend package
- [x] Step 2 — Configuration and the env template
- [x] Step 3 — PostgreSQL in Docker Compose
- [x] Step 4 — Tables, constraints, and the first migration
- [ ] Step 5 — Pydantic domain contracts
- [ ] Step 6 — Run state machine
- [ ] Step 7 — Plan graph validation
- [ ] Step 8 — Budgets and error classification
- [ ] Step 9 — Repositories and transactional commits
- [ ] Step 10 — Deterministic demo providers
- [ ] Step 11 — Safe calculator
- [ ] Step 12 — Search tool on the demo provider
- [ ] Step 13 — Page fetch and SSRF defenses
- [ ] Step 14 — Tool gateway
- [ ] Step 15 — Supervisor planning and one repair
- [ ] Step 16 — Create-run API and the planning worker
- [ ] Step 17 — Research worker and the scheduler
- [ ] Step 18 — Evidence critic and citation checks
- [ ] Step 19 — Human approval gate
- [ ] Step 20 — Synthesizer, report persistence, and Markdown download
- [ ] Step 21 — Pause, resume, and cancel
- [ ] Step 22 — SSE with replay
- [ ] Step 23 — LangGraph checkpoints and restart recovery
- [ ] Step 24 — Crash-test command and the pre-commit window
- [ ] Step 25 — One live model provider and one live search provider
- [ ] Step 26 — Evaluation dataset, runner, and results API
- [ ] Step 27 — Fault injection
- [ ] Step 28 — Tracing and structured logs
- [ ] Step 29 — Connect the existing frontend seam
- [ ] Step 30 — Documentation and the demo script
