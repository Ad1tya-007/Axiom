.PHONY: db

db:
	docker compose up -d postgres
	@cid=$$(docker compose ps -q postgres); \
	until [ "$$(docker inspect -f '{{.State.Health.Status}}' "$$cid")" = "healthy" ]; do \
		sleep 1; \
	done
