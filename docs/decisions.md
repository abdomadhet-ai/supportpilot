# Design decisions

Each entry: what we decided, and why. Newest at the bottom.

## D1. OpenAI instead of Claude for the LLM and embeddings (phase 1)
The original brief named the Claude API. The owner uses an OpenAI key, so the first
implementation is OpenAI (`openai` SDK): Structured Outputs (JSON schema) for classification,
function calling for action proposals, and `text-embedding-3-small` for embeddings. Both sit
behind `LLMProvider` / `EmbeddingProvider` interfaces (phase 3/4), so another provider is a new
class plus an env var, not a rewrite.

## D2. Tenant isolation at the ORM session level (phase 1)
Every tenant-owned table has `tenant_id`. Instead of trusting each query to add
`WHERE tenant_id = ...`, `app/db/tenancy.py` hooks SQLAlchemy:
- `do_orm_execute` adds `tenant_id = :tid` to every ORM SELECT, UPDATE and DELETE
  (joins and relationship loads included) once `session.info["tenant_id"]` is set.
- `before_flush` stamps new rows with that tenant and refuses rows of another tenant.

The auth dependency sets the tenant from the JWT, so a route cannot forget it. Tests in
`tests/test_tenancy.py` cover reads, joins, bulk updates/deletes and writes.
Raw SQL (`text()`) is not filtered: it must add the tenant condition itself.
Postgres Row-Level Security is a possible second layer later.

## D3. Synchronous SQLAlchemy (phase 1)
Celery workers are synchronous, and the API's DB calls are short. One sync code path keeps
the pipeline modules usable from both the API and the worker. FastAPI runs sync routes in a
thread pool.

## D4. Enums stored as VARCHAR, not native Postgres enums (phase 1)
Adding a category or status is a code change with no `ALTER TYPE` migration.
Values are still validated by SQLAlchemy and Pydantic.

## D5. Fixed embedding size: vector(1536) (phase 1)
pgvector indexes need a fixed dimension. 1536 matches `text-embedding-3-small`. A model with a
different size needs a migration and a re-index. Phase 4 adds a startup check that `EMBEDDING_DIM` matches.

## D6. Tunable rules live in `tenants.settings` (JSONB) (phase 1)
Auto-send confidence, refund escalation amount, repeat-contact count, category → team, etc.
are read through the typed `TenantSettings` model with defaults, so a missing key never breaks
a tenant. Tables (`action_policies`, `sla_policies`) are used where rows are edited one by one.

## D7. Login needs the tenant slug (phase 1)
The same email may exist in two tenants (unique per tenant). Login takes
`{tenant, email, password}`; the dashboard can prefill the slug from the subdomain later.
Failed logins return the same 401 and still run bcrypt, so they do not reveal which emails exist.

## D8. Relaxed email validation (phase 1)
`EmailStr` rejects reserved domains such as `.test` used in demo data, so emails are checked
with a simple pattern instead. Real verification happens when an email is actually sent.

## D9. Ingest stores the raw event first, then enqueues (phase 2)
`POST /api/v1/ingest/{channel_id}` only authenticates, validates, de-duplicates and writes an
`inbound_events` row, then enqueues its id. All processing is in the Celery worker. If Redis is
down, the row stays `received` and the `pipeline.requeue_stale` beat task re-enqueues it every
minute, so no message is lost. The API answers 202 in milliseconds regardless of LLM latency.

## D10. Per-channel ingest keys (phase 2)
Each channel has its own random key (`X-Ingest-Key`); only its SHA-256 is stored. The key is shown
once at creation or rotation. Unknown channel and wrong key return the same 401.

## D11. De-duplication in two places (phase 2)
At ingest: the provider message id, or (when there is none) sender + thread + text within a
10-minute window. In the worker: the message's `dedup_hash` is unique per tenant, so a message
that reaches the worker twice is stored once and the event is marked `duplicate`.

## D12. Threading order (phase 2)
A message joins an existing, not-closed ticket by, in order: (1) a message id it replies to
(email In-Reply-To / References), (2) the same conversation id on the same channel (email thread
root, chat session), (3) for email replies only, the same customer + same subject within 7 days.
A reply to a `resolved` ticket reopens it; a `closed` ticket is never reopened (new ticket).

## D13. Per-sender lock in the worker (phase 2)
Intake takes a Postgres transaction-level advisory lock on tenant + sender, so two messages from
one sender handled by two workers at once cannot create two customers or two tickets
(covered by `tests/test_intake_concurrency.py`).

## D14. Rate limiting fails open (phase 2)
Fixed-window limits in Redis: 120/min per channel (configurable) and 600/min per IP. If Redis
is unreachable requests are allowed and a warning is logged: ingestion staying up matters more.

## D15. Structured outputs, never free-text parsing (phase 3)
Classification uses OpenAI Structured Outputs: the Pydantic model `ClassificationOutput` is
sent as a strict JSON schema and the SDK returns a validated object. A test checks the schema
is accepted by strict mode. A model refusal is not retried: it falls back to "general,
confidence 0", which sends the ticket to a person.

## D16. PII masking before the LLM (phase 3)
Emails, phones (incl. Arabic-Indic digits), Luhn-valid card numbers, IBANs and Egyptian national
IDs become placeholders (`[PHONE_1]`) in `messages.body_redacted`; only that text is sent to the
model. Order ids, amounts and dates stay. The placeholder→value mapping is kept in memory for
the run only, never stored. Customer names are not masked yet (needs NER; noted for phase 8).

## D17. Escalation = keyword rules OR model flags OR tenant rules (phase 3)
Sensitive topics are caught by two independent signals so one missing does not let a case
through: fixed Arabic/Egyptian/English keyword lists (Arabic letters normalized; English matched
as whole words) and the classifier's flags. Each reason is recorded with its source (`rule`,
`model`, `both`). Tenant rules add refund-over-limit, very negative VIP/premium, repeat contact
(3rd message on a ticket, or 3rd ticket of the same category in 14 days) and low confidence.
The "no relevant KB source" rule arrives with retrieval in phase 4/5.
An escalated ticket still gets a priority and SLA; later phases may draft a reply for the
agent, but never send one automatically.

## D18. Priority = model suggestion adjusted by rules (phase 3)
Safety, violence, legal, fraud and security reasons force `urgent`. VIP, very negative
sentiment and repeat contact each raise one level. The reason text lists every adjustment.
SLA deadlines come from `sla_policies` (tier × priority), measured from ticket creation.

## D19. A missing API key fails fast and is recoverable (phase 3)
Without `OPENAI_API_KEY` an inbound message is stored, marked `failed` with a clear error, and
not retried in a loop. `make analyse` retries failed messages and classifies unclassified
tickets once the key is set.

## D20. Hybrid search with Reciprocal Rank Fusion (phase 4)
Each query runs two searches over current, indexed chunks: pgvector cosine distance (HNSW
index) and Postgres full text (`simple` config, any-word query). The two ranked lists are
merged with RRF (k=60), which needs no score calibration between the two. No extra re-ranking
model yet: with a few hundred articles RRF is good enough and adds no latency or cost; a
cross-encoder or LLM re-ranker can be added inside `hybrid_search` later.

## D21. Relevance threshold on cosine similarity (phase 4)
A passage counts as a source only if its vector similarity is ≥ `kb_min_relevance`
(tenant setting, default 0.30). Measured on the demo KB with `text-embedding-3-small`:
right answers 0.34–0.58 (Arabic and English, across languages), unrelated questions
0.06–0.29. Below the threshold the question is stored in `kb_gaps` and shown to supervisors.

## D22. Versioning keeps every version, searches only the current one (phase 4)
Uploading with `replaces` creates version n+1 and sets the old row's `is_current = false`;
its chunks stay but are excluded from search. Archive does the same without a new version.
Re-index rebuilds a document's chunks from its stored text.

## D23. Chunking (phase 4)
Split on Markdown headings, then paragraphs, into ~900-character chunks with ~150 characters of
overlap; each chunk starts with "title — heading" so it makes sense on its own and the
keyword search sees the title. Character-based, which works the same for Arabic and English.
Scanned PDFs (images) are rejected with a clear message: OCR is out of scope.

## D24. Grounded drafts with validated citations (phase 5)
The draft prompt gives numbered sources (`S1`…) and allows only facts from them. The model
returns `{reply, answerable, cited_sources, confidence, reason}` (structured output). Cited ids
are checked against the sources actually given; a reply that cites none (or only unknown ids),
or that the model calls not answerable, has its confidence capped at 0.3. Placeholders such as
`[EMAIL_1]` in the reply are restored to the customer's real values before saving.
With no relevant source, no draft is generated and the ticket goes to a person
(`no_kb_sources` escalation), which also avoids paying for a reply we would not trust.

## D25. Auto-send needs every condition (phase 5)
Not escalated, a draft exists, answerable, confidence ≥ `auto_send_min_confidence` (0.85),
category in `auto_send_categories` (shipping, general by default), no action waiting for
approval, and the run allows it. Re-generation from the dashboard and `make analyse`
never auto-send. Every decision lists its blockers in the audit log.

## D26. Outbound delivery is log-only in the MVP (phase 5)
Replies are stored as outbound messages and audited, and a per-channel `ChannelSender` is
called; today every channel uses `LogSender`, which does not reach the customer. Real
senders (SMTP/SendGrid, chat push, WhatsApp) plug in at `app/channels/outbound.py`.

## D27. The model proposes, the policy engine decides (phase 6)
The actions step asks the model for tool calls as a strict structured output (a union of one
typed model per tool). Each call goes to `app/tools/policy.py`, which validates the arguments
and checks, in order: unknown tool / bad args → forbidden; the customer id and the order must
belong to this ticket's customer → otherwise forbidden (this is what defeats "refund someone
else's order" injections); amount above the order total or `forbidden_above` → forbidden;
then the tenant mode (auto/approval/forbidden) made stricter by `max_auto_amount`,
`requires_identity_check`, `requires_customer_confirmation`, and "ticket is escalated"
(state-changing tools need approval). `app/tools/executor.py` is the only caller of adapters.

## D28. Approval re-checks the policy (phase 6)
Approving runs the policy again (limits may have changed), enforces `approver_roles`
(refunds: supervisor/admin in the demo), then executes. An agent running a tool from the
dashboard counts as its own approver only when their role may approve.

## D29. Actions run before drafting (phase 6)
Lookups (order status, account) run first so the reply can state live facts, cited as `T1`…;
pending approvals are passed to the draft as `<pending_action>` so the reply says "the team
is reviewing" instead of promising. Re-analysis reuses an existing pending/executed
state-changing action instead of filing it twice. Safety/violence tickets get no automation.

## D30. Identity verification is by channel (phase 6)
Email from the address on file counts as verified; web chat and API identities are claims.
`reset_password_link` (requires_identity_check) therefore runs automatically only by email;
from chat it waits for an agent. The link always goes to the email on file, never to an
address taken from the message.

## D31. Mock adapters (phase 6)
`MockOrderSystem` / `MockAccountSystem` serve `seed/fixtures/orders.json` in memory; state
changes (refunds, address changes) live in one process only. Real systems implement the
protocols in `app/tools/adapters/base.py`.

## D32. Dashboard is a client-side app over the API (phase 7)
Next.js App Router pages are client components calling the REST API with the JWT. The token
is kept in `localStorage` for simplicity; the trade-off is exposure to XSS, mitigated by React
escaping and no `dangerouslySetInnerHTML`. Moving to an httpOnly cookie + CSRF token is the
production step. Live updates use polling (inbox 15 s, ticket 10 s) instead of websockets.

## D33. Arabic/English without an i18n library (phase 7)
Two typed dictionaries (`frontend/lib/i18n.tsx`), one for UI text and one for API enum
values (statuses, reasons, tools). The switch sets `lang`/`dir` on `<html>`; layout uses
logical Tailwind utilities (`ms-`, `me-`, `border-e`, `text-start`), so one markup serves both
directions. Customer content uses `dir="auto"` per block, so an English message reads LTR
inside the Arabic UI and vice versa; ids, JSON and policy reasons are isolated as LTR.

## D34. Analytics computed on demand from the operational tables (phase 8)
No separate warehouse or rollup tables: at MVP volume the queries are cheap and always
consistent. Model usage comes from the audit log, where every LLM step records tokens, cost
and latency, so classification, actions and drafting are counted the same way. Rollups (or a
read replica) are the step when a tenant has hundreds of thousands of tickets.

## D35. The evaluation runs the real code without a database (phase 8)
`app/evaluation.py` calls the same masking, prompt, sensitivity rules and priority rules as the
pipeline, so a prompt or rule change is measured exactly as it will run. Priority is scored
exact and "within one level", because the labels themselves are a judgement call. The prompt
was tuned twice against this set (see README), so the numbers are optimistic.

## D36. Simulated model for load tests (phase 8)
`LLM_PROVIDER=fake` answers from keywords with a configurable delay. The load test measures
the system around the model (ingest, queue, locks, dedup, database), which a real model would
only make slower and cost money for 1000 tickets. Model quality is measured by `make eval`.

## D37. Login throttling and request hardening (phase 8)
Per-IP and per-account limits on sign-in (fail open if Redis is down, as D14), failed sign-ins
audited without secrets, chunked request bodies refused because their size cannot be checked
up front, and security headers on both the API and the dashboard.

## D38. Self-service workspaces and team management
Anyone who can reach the app can create a workspace (`POST /auth/signup`): the workspace,
its first admin, and the same defaults as the demo (`app/core/tenant_defaults.py`: channels,
SLA grid, action policies), then signs in at once. Limited to 5 per IP per hour, reserved names
refused, and `ALLOW_SIGNUP=false` turns it off for a private install. No email verification yet
(there is no outbound email). New channels get no ingest key: the admin creates it in Settings,
and it is shown once. Admins manage members (`PATCH /users/{id}`: role, team, active, new
password); an admin cannot remove their own admin access and a workspace always keeps one
active admin.
