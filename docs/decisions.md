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
