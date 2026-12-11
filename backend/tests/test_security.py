"""Phase 8 hardening: login throttling, failed-login audit, body limits, headers."""

from sqlalchemy import select

from app.db.models import AuditLog


def test_login_is_throttled_per_account(client, two_tenants):
    body = {"tenant": "acme", "email": "agent@acme.test", "password": "wrong"}
    codes = [client.post("/api/v1/auth/login", json=body).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    # Even the right password is refused while throttled.
    ok = {**body, "password": "correct-horse-battery"}
    assert client.post("/api/v1/auth/login", json=ok).status_code == 429
    # Another account is not affected.
    other = {"tenant": "acme", "email": "admin@acme.test", "password": "correct-horse-battery"}
    assert client.post("/api/v1/auth/login", json=other).status_code == 200


def test_failed_login_is_audited_without_secrets(client, db, two_tenants):
    client.post("/api/v1/auth/login",
                json={"tenant": "acme", "email": "agent@acme.test", "password": "s3cret-guess"})
    client.post("/api/v1/auth/login",
                json={"tenant": "acme", "email": "nobody@acme.test", "password": "x"})
    rows = db.scalars(select(AuditLog).where(AuditLog.event == "user.login_failed")
                      .execution_options(skip_tenant_filter=True)).all()
    assert sorted(r.payload["known_user"] for r in rows) == [False, True]
    assert all("s3cret" not in str(r.payload) for r in rows)


def test_security_headers_and_chunked_body(client):
    r = client.get("/healthz")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"

    def chunks():
        yield b'{"tenant": "acme",'
        yield b' "email": "a@b.c", "password": "x"}'

    r = client.post("/api/v1/auth/login", content=chunks(),
                    headers={"content-type": "application/json"})
    assert r.status_code == 411
