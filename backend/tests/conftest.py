"""Tests run against a real Postgres (supportpilot_test) migrated with Alembic.

Each test runs inside a transaction that is rolled back, so tests never see each other's data.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.orm import Session

import app.db.tenancy  # noqa: F401
from app.config import get_settings
from app.core.security import hash_password
from app.db.enums import Role
from app.db.models import Tenant, User
from app.db.session import get_db
from app.main import app

TEST_DB_URL = os.environ.get("TEST_DATABASE_URL", get_settings().test_database_url)
PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(TEST_DB_URL)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def connection(engine) -> Iterator[Connection]:
    conn = engine.connect()
    trans = conn.begin()
    yield conn
    trans.rollback()
    conn.close()


def _session(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


@pytest.fixture
def db(connection) -> Iterator[Session]:
    """A session with no tenant set (like the seed script)."""
    s = _session(connection)
    yield s
    s.close()


@pytest.fixture
def client(connection) -> Iterator[TestClient]:
    def _get_db():
        s = _session(connection)
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_tenant(db: Session, slug: str) -> tuple[Tenant, dict[Role, User]]:
    tenant = Tenant(name=slug.title(), slug=slug, settings={})
    db.add(tenant)
    db.flush()
    users = {}
    for role in Role:
        u = User(
            tenant_id=tenant.id,
            email=f"{role.value}@{slug}.test",
            full_name=f"{role.value} {slug}",
            password_hash=hash_password(PASSWORD),
            role=role,
        )
        db.add(u)
        users[role] = u
    db.commit()
    return tenant, users


@pytest.fixture
def two_tenants(db):
    return make_tenant(db, "acme"), make_tenant(db, "globex")


def login(client: TestClient, tenant: str, email: str, password: str = PASSWORD):
    return client.post(
        "/api/v1/auth/login", json={"tenant": tenant, "email": email, "password": password}
    )


def auth_headers(client: TestClient, tenant: str, email: str) -> dict[str, str]:
    r = login(client, tenant, email)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# --- phase 2 helpers ---------------------------------------------------------------

from app.core import ingest_keys  # noqa: E402
from app.core.ratelimit import MemoryRateLimiter, get_rate_limiter  # noqa: E402
from app.db.enums import ChannelType  # noqa: E402
from app.db.models import Channel  # noqa: E402


@pytest.fixture(autouse=True)
def limiter() -> Iterator[MemoryRateLimiter]:
    """A fresh in-memory limiter per test (login and ingest limits must not leak)."""
    lim = MemoryRateLimiter()
    app.dependency_overrides[get_rate_limiter] = lambda: lim
    yield lim
    app.dependency_overrides.pop(get_rate_limiter, None)


@pytest.fixture
def enqueued(monkeypatch) -> list:
    """Captures event ids the ingest API would send to Celery."""
    sent: list = []
    monkeypatch.setattr("app.workers.enqueue.enqueue_inbound", lambda eid: sent.append(eid))
    return sent


def make_channel(db: Session, tenant: Tenant, type_: ChannelType, **config) -> tuple[Channel, str]:
    ch = Channel(tenant_id=tenant.id, type=type_, name=f"{type_.value} channel", config=config)
    key = ingest_keys.new_key()
    ingest_keys.set_key(ch, key)
    db.add(ch)
    db.commit()
    return ch, key


# --- phase 3: a fake LLM is used everywhere unless a test sets its own handlers -----

from app.llm.fake import FakeLLM  # noqa: E402

NEUTRAL_CLASSIFICATION = {
    "category": "general", "sentiment": "neutral", "language": "en",
    "intent": "ask a question", "summary": "Customer asks a question.",
    "suggested_priority": "low", "priority_reason": "question",
    "flags": {"legal_threat": False, "safety_risk": False, "violence_threat": False,
              "fraud_or_account_takeover": False, "security_breach": False,
              "wants_human": False},
    "refund_amount": None, "confidence": 0.9,
}


def classification(**overrides) -> dict:
    flags = {**NEUTRAL_CLASSIFICATION["flags"], **overrides.pop("flags", {})}
    return {**NEUTRAL_CLASSIFICATION, **overrides, "flags": flags}


def draft(**overrides) -> dict:
    return {"reply": "Delivery takes 3-5 business days.", "answerable": True,
            "cited_sources": ["S1"], "confidence": 0.9, "reason": "covered by policy",
            **overrides}


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch) -> FakeLLM:
    llm = FakeLLM(handlers={"classify": lambda user: classification(),
                            "draft": lambda user: draft(),
                            "actions": lambda user: {"calls": [], "reason": "none needed"}})
    monkeypatch.setattr("app.pipeline.classify.get_llm", lambda: llm)
    monkeypatch.setattr("app.pipeline.actions.get_llm", lambda: llm)
    monkeypatch.setattr("app.pipeline.draft.get_llm", lambda: llm)
    return llm


# --- phase 4: fake embeddings everywhere ---------------------------------------------

from app.llm.embeddings import FakeEmbeddingProvider  # noqa: E402


@pytest.fixture(autouse=True)
def fake_embedder(monkeypatch) -> FakeEmbeddingProvider:
    emb = FakeEmbeddingProvider()
    monkeypatch.setattr("app.kb.search.get_embedder", lambda: emb)
    monkeypatch.setattr("app.kb.indexing.get_embedder", lambda: emb)
    return emb


@pytest.fixture
def kb_indexed_inline(monkeypatch, connection):
    """Make the API index KB documents immediately instead of via Celery."""
    from app.db.models import KBDocument
    from app.db.tenancy import set_tenant
    from app.kb.indexing import index_document

    def run_now(tenant_id, doc_id):
        s = _session(connection)
        set_tenant(s, tenant_id)
        index_document(s, s.get(KBDocument, doc_id))
        s.commit()
        s.close()

    monkeypatch.setattr("app.workers.enqueue.enqueue_kb_index", run_now)


# --- phase 6: fresh mock store systems for every test --------------------------------

from app.tools.adapters import Adapters  # noqa: E402
from app.tools.adapters.mock import MockAccountSystem, MockOrderSystem  # noqa: E402


@pytest.fixture(autouse=True)
def adapters(monkeypatch) -> Adapters:
    a = Adapters(orders=MockOrderSystem(), accounts=MockAccountSystem())
    monkeypatch.setattr("app.tools.executor.get_adapters", lambda: a)
    return a
