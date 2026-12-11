.PHONY: up down logs migrate migration seed analyse test lint shell eval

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

eval:          ## Run the evaluation set (added in phase 8)
	@echo "The evaluation set is added in phase 8."
