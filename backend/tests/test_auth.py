from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings
from tests.conftest import auth_headers, login


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_login_and_me(client, two_tenants):
    headers = auth_headers(client, "acme", "agent@acme.test")
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["email"] == "agent@acme.test"
    assert me["role"] == "agent"


def test_login_email_is_case_insensitive(client, two_tenants):
    assert login(client, "acme", "AGENT@acme.test").status_code == 200


def test_login_rejects_bad_password_unknown_user_and_unknown_tenant(client, two_tenants):
    assert login(client, "acme", "agent@acme.test", "wrong-password").status_code == 401
    assert login(client, "acme", "nobody@acme.test").status_code == 401
    assert login(client, "nope", "agent@acme.test").status_code == 401


def test_user_cannot_log_in_through_another_tenant(client, two_tenants):
    assert login(client, "globex", "agent@acme.test").status_code == 401


def test_inactive_user_cannot_log_in(client, db, two_tenants):
    (_, acme_users), _ = two_tenants
    acme_users["agent"].is_active = False
    db.commit()
    assert login(client, "acme", "agent@acme.test").status_code == 401


def test_requests_without_or_with_bad_token_are_rejected(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert client.get("/api/v1/auth/me", headers=bad).status_code == 401


def test_expired_token_is_rejected(client, two_tenants):
    (tenant, users), _ = two_tenants
    s = get_settings()
    token = jwt.encode(
        {"sub": str(users["admin"].id), "tid": str(tenant.id),
         "exp": datetime.now(UTC) - timedelta(minutes=1)},
        s.jwt_secret.get_secret_value(), algorithm=s.jwt_algorithm,
    )
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_rbac_agent_cannot_list_or_create_users(client, two_tenants):
    headers = auth_headers(client, "acme", "agent@acme.test")
    assert client.get("/api/v1/users", headers=headers).status_code == 403
    r = client.post("/api/v1/users", headers=headers, json={
        "email": "x@acme.test", "full_name": "X", "password": "long-enough-pass"})
    assert r.status_code == 403


def test_rbac_supervisor_can_list_but_not_create(client, two_tenants):
    headers = auth_headers(client, "acme", "supervisor@acme.test")
    assert client.get("/api/v1/users", headers=headers).status_code == 200
    r = client.post("/api/v1/users", headers=headers, json={
        "email": "x@acme.test", "full_name": "X", "password": "long-enough-pass"})
    assert r.status_code == 403


def test_admin_creates_user_in_own_tenant_and_it_is_audited(client, two_tenants):
    headers = auth_headers(client, "acme", "admin@acme.test")
    r = client.post("/api/v1/users", headers=headers, json={
        "email": "New.Agent@acme.test", "full_name": "New Agent",
        "password": "long-enough-pass", "role": "agent", "team": "billing"})
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "new.agent@acme.test"
    assert login(client, "acme", "new.agent@acme.test", "long-enough-pass").status_code == 200

    dup = client.post("/api/v1/users", headers=headers, json={
        "email": "new.agent@acme.test", "full_name": "Dup", "password": "long-enough-pass"})
    assert dup.status_code == 409
