# SupportPilot

AI customer-support platform: receives customer messages (email, web chat, API), classifies and
prioritises them, answers from the knowledge base with citations, proposes controlled actions,
and hands sensitive cases to people. Arabic (including Egyptian dialect) and English.

> Status: **all 8 phases done** (MVP). See [docs/decisions.md](docs/decisions.md).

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

## Send a message in

The seed gives the demo channels the key in `SEED_INGEST_KEY`; the API log prints each
channel's URL on start (`docker compose logs api | grep ingest`).

```bash
curl -X POST localhost:8000/api/v1/ingest/<channel_id> \
  -H 'X-Ingest-Key: spk_dev_demo_ingest_key' -H 'content-type: application/json' \
  -d '{"session_id":"s1","visitor":{"email":"ahmed@example.com"},"text":"فين الأوردر بتاعي؟"}'
```

Payload per channel type:

| Channel | Payload |
|---|---|
| `email` | `message_id`, `from_email`, `from_name?`, `subject?`, `text` or `html`, `in_reply_to?`, `references?`, `attachments?` |
| `webchat` | `session_id`, `visitor{id?, email?, phone?, name?}`, `text`, `message_id?`, `page_url?` |
| `api` | `customer{external_id?, email?, phone?, name?}`, `text`, `thread_id?`, `message_id?`, `subject?`, `attachments?`, `metadata?` |

The response is `202 {"event_id", "duplicate"}`; the worker then creates or updates the ticket,
masks personal data, classifies it (category, sentiment, language, intent), checks whether a
person must handle it, and sets priority, team and SLA. Every step is in `audit_log`.

The seeded demo tickets are not classified on start (that would spend API credit). After you set
`OPENAI_API_KEY`, run `make analyse` once: it classifies them and retries any message that
failed while the key was missing.
New channels and keys: `POST /api/v1/channels` (admin), `POST /api/v1/channels/{id}/rotate-key`.

## Knowledge base

Upload PDF, DOCX, Markdown, HTML or text (`POST /api/v1/kb/documents`, multipart; send
`replaces=<id>` to upload a new version), add FAQs (`POST /api/v1/kb/faq`), and register URLs
(`POST /api/v1/kb/urls`, stored only: fetching is not built yet). Documents are chunked and
embedded by the worker. Try the search with `GET /api/v1/kb/search?q=...`; questions with no
good match are listed at `GET /api/v1/kb/gaps`. `make analyse` also indexes pending documents
(the seeded articles).

## Agent API

`GET /api/v1/tickets` (inbox; filters `status`, `priority`, `category`, `channel`, `team`,
`assignee=me|none|<id>`, `sla=at_risk|breached`, `q`), `GET /api/v1/tickets/{id}` (conversation,
classification with reasons, draft with sources, escalations, actions, customer), and
`POST .../reply` (send draft as is or edited, or own text), `.../regenerate`, `.../notes`,
`.../escalate`, `.../assign`, `.../status`.

Replies are recorded and audited but **not delivered** yet: every channel uses a log-only
sender (`app/channels/outbound.py`).

## Actions

`GET /api/v1/tools`, `GET /api/v1/actions?status=pending_approval`,
`POST /api/v1/actions/{id}/approve|reject`, `POST /api/v1/tickets/{id}/actions`
(an agent runs a tool; the policy still decides). Settings: `GET|PUT /api/v1/settings`,
`/settings/action-policies[/{tool}]`, `/settings/sla`.

## Dashboard

Open http://localhost:3000 and either:

- **Create your own workspace** ("New here? Create a workspace"): company name, a workspace id
  you sign in with, and your admin email and password. It starts empty: default channels,
  SLA grid and action policies, no tickets, no knowledge base. You land on Settings → Channels,
  where you create a channel key (shown once) and get a ready-to-run test command.
  Sign-up is on by default; set `ALLOW_SIGNUP=false` for a private install.
- **Or try the demo**: workspace `demo`, `admin@demo.test`, the `SEED_PASSWORD` from `.env`.

Arabic by default; switch to English at the bottom of the sidebar.

| Page | What it does |
|---|---|
| Inbox | Open tickets sorted by priority, then SLA due time; filters for status, priority, category, channel, assignee, SLA risk; search |
| Ticket | Conversation; AI draft with confidence and sources (send as is / edit and send / regenerate); internal notes; escalate, assign, resolve, close; escalation reasons; actions with approve / reject; run a tool; customer panel; AI analysis with cost and latency |
| Approvals | Every action waiting for approval across tickets |
| Knowledge base | Documents (upload, new version, re-index, archive), FAQ, URL (stub), knowledge gaps, search tester |
| Settings | Auto-send and escalation thresholds, team routing; **Team** (add members, change role/team, deactivate, set a new password); **Channels** (ingest addresses, create or replace keys, add channels); action policies; SLA grid. Admins edit, supervisors view |

## Analytics

`GET /api/v1/analytics?days=30` (supervisor/admin) and the Analytics page: volume by day,
category and channel; auto-resolve rate (an AI reply and never a human one); escalation rate;
time to first response (median/average); first-response SLA met; AI draft edit rate; model
tokens, cost and latency per pipeline step and per ticket; CSAT is a stub (not collected yet).
Each ticket also shows its own model calls, tokens, cost and latency.

## Quality: evaluation

`eval/tickets.jsonl` holds 50 labelled tickets (25 Arabic incl. Egyptian, 25 English) with the
expected category, priority, escalation and escalation reasons, including legal threats,
self-harm, violence, phishing, account takeover, large refunds, an unhappy VIP, a request for
a human and prompt-injection attempts. `make eval` runs the real masking, prompt, rules and
priority code against the configured model and writes `eval/results/<time>.json`.

Latest run (gpt-4o-mini, 50 tickets, $0.012, p50 2.0 s per ticket):

| Field | All | Arabic | English |
|---|---|---|---|
| category | 100% | 100% | 100% |
| escalate (yes/no) | 100% | 100% | 100% |
| escalation reasons | 100% | 100% | 100% |
| priority, exact | 78% | 72% | 84% |
| priority, within one level | 100% | 100% | 100% |

Escalation recall and precision: 100% / 100%. Caveat: the classification prompt was refined
twice against this same set (sentiment wording and where phishing belongs), so these numbers
are optimistic; add a held-out set before trusting them for a new tenant.

## Load test

`make loadtest` stops the normal worker, starts one with `LLM_PROVIDER=fake`
(1 s simulated latency per model call, concurrency 16), sends 1000 messages (plus 20 webhook
retries) from 50 concurrent senders to a separate `loadtest` tenant, waits for the workers and
checks the database. Latest result:

| Measure | Result |
|---|---|
| Events processed / failed | 1000 / 0 |
| Duplicates (retries) stored | 0 (messages = 1000 unique) |
| Tickets = chat sessions, customers = visitors, duplicate customers | ✅ / ✅ / 0 |
| End-to-end throughput | 6.6 tickets/s (≈ 16 workers ÷ 3 model calls of 1 s: model-bound) |
| Event latency received → processed | p50 43 s, p95 68 s (queue backlog of a 1000-ticket burst) |
| Ingest | 1020 accepted (HTTP 202); 550 extra attempts got 429 from the 600/min per-IP limit and were retried |

Throughput grows with worker concurrency (the work is mostly waiting on the model API); the
per-IP ingest limit is what a single sending server hits first.

## Security

- JWT (HS256) with RBAC: admin, supervisor, agent; the app refuses to start in production with
  the default secret. Every query is tenant-scoped in the ORM (see D2).
- Sign-in: per-IP (30/min) and per-account (10 per 15 min) limits; failed sign-ins are audited
  without the password; constant-time check for unknown users.
- Ingest: per-channel keys stored as SHA-256, per-IP and per-channel rate limits, payload
  validation, request size limits (512 KB, 11 MB for uploads, chunked bodies refused).
- Personal data is masked before any text reaches the model; placeholders are restored only
  in the reply to the same customer.
- Prompt injection: customer text and KB text are marked as untrusted data in every prompt; the
  model can only propose tools, and the policy engine checks ownership, amounts and limits
  whatever the model asked (see D27).
- Security headers on the API and the dashboard (CSP, frame denial, nosniff, no referrer).
- Full audit trail: pipeline steps, decisions, replies, actions, approvals, settings changes.
- Known gaps for production: JWT in `localStorage` (move to httpOnly cookie + CSRF), no
  per-user API rate limit, no SSO/2FA, mock adapters only, outbound replies are log-only,
  audit payloads of actions include the inputs (e.g. an address).

## Common commands

| Command | What it does |
|---|---|
| `make up` / `make down` | start / stop everything |
| `make test` | backend tests (real Postgres, each test rolled back) |
| `make migration m="..."` | new Alembic migration from model changes |
| `make seed` | load demo data (`python -m seed.run --reset` to recreate) |
| `make analyse` | index pending KB documents, retry failed messages, classify unclassified tickets (uses OpenAI) |
| `make eval` | run the 50 labelled Arabic/English tickets against the configured model; per-field accuracy + failures |
| `make loadtest` | 1000 tickets through ingest + queue + pipeline with a simulated model (no API cost) |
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

Pipeline steps, each its own module in `backend/app/pipeline/`:

| # | Step | Module | Status |
|---|---|---|---|
| 1 | normalize, dedupe, thread into ticket | `intake.py`, `normalize.py` | ✅ |
| 2 | mask personal data | `pii.py` | ✅ |
| 3 | classify (structured output) | `classify.py` | ✅ |
| 4 | sensitivity → escalate to a person | `sensitivity.py` | ✅ |
| 5 | priority, team, SLA | `priority.py` | ✅ |
| 6 | knowledge-base retrieval (hybrid search, gaps) | `retrieve.py`, `app/kb/` | ✅ |
| 7 | draft reply with sources and confidence | `draft.py` | ✅ |
| 8 | propose actions → policy engine (runs before 6) | `actions.py`, `app/tools/` | ✅ |
| 9 | route: auto-send or human review | `route.py` | ✅ |

The LLM is behind `app/llm/base.py:LLMProvider` (OpenAI implementation in
`openai_provider.py`; tests use `fake.py`, so they need no key and cost nothing).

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

### Add a channel (e.g. WhatsApp)
1. Create `backend/app/channels/whatsapp.py` with a class that has
   `channel_type = ChannelType.whatsapp` and `parse(raw) -> InboundMessage`
   (validate the provider JSON with a Pydantic model; set `thread_key` to the conversation id
   and `customer.phone` to the sender).
2. Register it in `ADAPTERS` in `backend/app/channels/registry.py`.
3. Add tests next to `tests/test_channels.py`. Creating the channel through
   `POST /api/v1/channels` then works, and the rest of the pipeline needs no change.
   (Provider webhook verification handshakes, if any, get their own small route.)

### Add an LLM provider (e.g. Claude)
Implement `LLMProvider.structured(system, user, schema, name)` in `app/llm/` (return a
validated Pydantic instance plus `LLMUsage` with tokens, cost and latency; raise `LLMRefused`
when the model refuses), add its prices to `pricing.py`, and select it in `factory.py` by
`LLM_PROVIDER`. Run `make eval` to compare it with the current model before switching.

### Add an action (tool)
1. In `backend/app/tools/registry.py`, add a Pydantic args model and a `Tool(...)` entry:
   name, description, args, `run(ctx, args)` (call an adapter, return a small dict),
   `default_mode`, `read_only`, and `order_arg` / `customer_arg` / `amount_arg` so the policy
   engine can run its ownership and amount checks.
2. Add a matching `Literal["your_tool"]` model to the union in `app/pipeline/actions.py` and one
   line to `ACTIONS_SYSTEM` in `app/llm/prompts.py`.
3. Optionally add a default row in `seed/data.py` (`ACTION_POLICIES`); admins can change it at
   `PUT /api/v1/settings/action-policies/{tool}`.

### Add an adapter (connect a real system)
Implement `OrderSystem` / `AccountSystem` from `app/tools/adapters/base.py` (raise
`NotFound` / `AdapterError` on failures) and return it from `get_adapters()` in
`app/tools/adapters/__init__.py`. Tools and policies do not change.
