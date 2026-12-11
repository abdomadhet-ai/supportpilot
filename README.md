# SupportPilot

AI customer-support platform: receives customer messages (email, web chat, API), classifies and
prioritises them, answers from the knowledge base with citations, proposes controlled actions,
and hands sensitive cases to people. Arabic (including Egyptian dialect) and English.

> Status: **phase 1 of 8 (foundation)**. See [docs/decisions.md](docs/decisions.md).

## Run it

Requirements: Docker Desktop.

```bash
cp .env.example .env      # then put your OPENAI_API_KEY in .env
docker compose up --build
```

| Service | URL |
|---|---|
| API + docs | http://localhost:8000/docs |
| Dashboard | http://localhost:3000 |

On start the API applies migrations and loads demo data (tenant `demo`).
Demo logins: `admin@demo.test`, `supervisor@demo.test`, `agent.billing@demo.test`,
`agent.tech@demo.test`, `agent.logistics@demo.test`, all with the password in `SEED_PASSWORD`.

```bash
curl -X POST localhost:8000/api/v1/auth/login -H 'content-type: application/json' \
  -d '{"tenant":"demo","email":"admin@demo.test","password":"<SEED_PASSWORD>"}'
```

## Common commands

| Command | What it does |
|---|---|
| `make up` / `make down` | start / stop everything |
| `make test` | backend tests (real Postgres, each test rolled back) |
| `make migration m="..."` | new Alembic migration from model changes |
| `make seed` | load demo data (`python -m seed.run --reset` to recreate) |
| `make lint` | ruff |

## Architecture

```mermaid
flowchart LR
  subgraph Channels
    E[Email] & W[Web chat] & A[API / webhook]
  end
  Channels --> I[Ingest API<br/>FastAPI]
  I --> Q[(Redis queue)]
  Q --> WK[Celery worker<br/>pipeline]
  WK --> DB[(Postgres 16<br/>+ pgvector)]
  WK --> LLM[OpenAI<br/>LLM + embeddings]
  WK --> T[Tool layer<br/>policy engine + adapters]
  UI[Next.js dashboard] --> API[REST API] --> DB
```

Pipeline steps (phases 2-6), each its own module in `backend/app/pipeline/`:
normalize & dedupe → PII masking → classify → sensitivity check → priority/SLA →
KB retrieval → draft reply → propose actions (policy engine) → route; every step is audited.

## Layout

```
backend/
  app/
    api/        REST routers
    core/       auth (JWT, RBAC), audit, tenant settings
    db/         models, enums, session, tenancy (automatic tenant filter)
    pipeline/   message-processing steps (phase 2+)
    llm/        LLMProvider / EmbeddingProvider (phase 3+)
    kb/         knowledge base indexing and search (phase 4)
    tools/      actions, policy engine, adapters (phase 6)
    channels/   inbound channel adapters (phase 2)
    workers/    Celery app and tasks
  alembic/      migrations
  seed/         demo data, KB articles, mock orders
  tests/
frontend/       Next.js + TypeScript + Tailwind (dashboard in phase 7)
eval/           evaluation set (phase 8)
docs/           design decisions
```

## Environment variables

All are documented in [.env.example](.env.example). Secrets (`OPENAI_API_KEY`, `JWT_SECRET`) live
only in `.env`, which is git-ignored. With `APP_ENV=production` the API refuses to start with
the default `JWT_SECRET`.

## Multi-tenancy

Every tenant-owned row has `tenant_id`. Once a request is authenticated, the session is bound to
the caller's tenant and SQLAlchemy adds the tenant filter to every ORM query automatically
(see `app/db/tenancy.py` and decision D2).

## Extending

Guides for adding a channel, an action/tool and an adapter are added with phases 2 and 6.
