.PHONY: db api worker

# make api and make worker use the host virtualenv (uvicorn and python on PATH).
# The compose api and worker services use backend/Dockerfile instead.

db:
	docker compose up -d postgres
	@cid=$$(docker compose ps -q postgres); \
	until [ "$$(docker inspect -f '{{.State.Health.Status}}' "$$cid")" = "healthy" ]; do \
		sleep 1; \
	done

api:
	uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

worker:
	PYTHONPATH=backend python -m app.worker
