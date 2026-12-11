.PHONY: loadtest up down logs migrate migration seed analyse test lint shell eval

up:            ## Build and start everything
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api worker

migrate:       ## Apply database migrations
	docker compose run --rm api alembic upgrade head

migration:     ## Create a migration: make migration m="message"
	docker compose run --rm api alembic revision --autogenerate -m "$(m)"

seed:          ## Load demo data (idempotent)
	docker compose run --rm api python -m seed.run

analyse:       ## Retry failed messages and classify unclassified tickets (uses the OpenAI key)
	docker compose run --rm api python -m app.pipeline.backfill --sync

test:          ## Run backend tests against the test database
	docker compose run --rm api pytest -q

lint:
	docker compose run --rm api ruff check .

shell:
	docker compose run --rm api bash

loadtest: ## 1000 tickets through the queue with a simulated LLM (no API cost)
	docker compose stop worker
	docker compose run -d --rm --name supportpilot-loadworker -e LLM_PROVIDER=fake -e FAKE_LLM_LATENCY_MS=1000 -e EMBEDDING_PROVIDER=fake worker celery -A app.workers.celery_app worker --concurrency=16 --loglevel=warning
	docker compose run --rm api python -m app.loadtest --n 1000; status=$$?; docker stop supportpilot-loadworker; docker compose start worker; exit $$status

eval: ## run the labelled eval set against the configured LLM
	docker compose run --rm api python -m app.evaluation
