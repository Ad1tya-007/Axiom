# Implementation status

Step 28 is in place: spans are JSON logs, a local traces file, and optional OTLP export. Run metrics are on `GET /api/runs/{id}`. The frontend is not connected yet.

## Checklist

- [x] Step 1 — Scaffold the backend package
- [x] Step 2 — Configuration and the env template
- [x] Step 3 — PostgreSQL in Docker Compose
- [x] Step 4 — Tables, constraints, and the first migration
- [x] Step 5 — Pydantic domain contracts
- [x] Step 6 — Run state machine
- [x] Step 7 — Plan graph validation
- [x] Step 8 — Budgets and error classification
- [x] Step 9 — Repositories and transactional commits
- [x] Step 10 — Deterministic demo providers
- [x] Step 11 — Safe calculator
- [x] Step 12 — Search tool on the demo provider
- [x] Step 13 — Page fetch and SSRF defenses
- [x] Step 14 — Tool gateway
- [x] Step 15 — Supervisor planning and one repair
- [x] Step 16 — Create-run API and the planning worker
- [x] Step 17 — Research worker and the scheduler
- [x] Step 18 — Evidence critic and citation checks
- [x] Step 19 — Human approval gate
- [x] Step 20 — Synthesizer, report persistence, and Markdown download
- [x] Step 21 — Pause, resume, and cancel
- [x] Step 22 — SSE with replay
- [x] Step 23 — LangGraph checkpoints and restart recovery
- [x] Step 24 — Crash-test command and the pre-commit window
- [x] Step 25 — One live model provider and one live search provider
- [x] Step 26 — Evaluation dataset, runner, and results API
- [x] Step 27 — Fault injection
- [x] Step 28 — Tracing and structured logs
- [ ] Step 29 — Connect the existing frontend seam
- [ ] Step 30 — Documentation and the demo script
