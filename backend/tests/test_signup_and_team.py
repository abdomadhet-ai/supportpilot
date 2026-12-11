"""Creating a workspace from the sign-up page, and managing its team."""

from sqlalchemy import select

from app.db.models import ActionPolicy, Channel, SLAPolicy, Tenant
from app.db.tenancy import set_tenant
from tests.conftest import auth_headers

SIGNUP = {"company_name": "متجر نور", "workspace": "nour-store", "full_name": "Nour Admin",
          "email": "Nour@Example.com", "password": "a-long-password-1"}


def h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_signup_creates_an_empty_workspace_with_defaults(client, db):
    r = client.post("/api/v1/auth/signup", json=SIGNUP)
    assert r.status_code == 201
    me = client.get("/api/v1/auth/me", headers=h(r.json()["access_token"])).json()
    assert me["role"] == "admin" and me["email"] == "nour@example.com"

    tenant = db.scalar(select(Tenant).where(Tenant.slug == "nour-store"))
    assert tenant.name == "متجر نور" and tenant.settings["auto_send_min_confidence"] == 0.85
    set_tenant(db, tenant.id)
    channels = db.scalars(select(Channel)).all()
    assert sorted(c.type.value for c in channels) == ["api", "email", "webchat"]
    assert all(not c.config.get("ingest_key_hash") for c in channels)  # admin makes keys
    assert len(db.scalars(select(SLAPolicy)).all()) == 12
    assert len(db.scalars(select(ActionPolicy)).all()) == 8

    # The new workspace sees only its own data, and can sign in normally.
    token = r.json()["access_token"]
    assert client.get("/api/v1/tickets", headers=h(token)).json() == []
    login = client.post("/api/v1/auth/login", json={
        "tenant": "nour-store", "email": "nour@example.com", "password": SIGNUP["password"]})
    assert login.status_code == 200


def test_signup_rejects_taken_reserved_and_bad_input(client, two_tenants, monkeypatch):
    assert client.post("/api/v1/auth/signup", json={**SIGNUP, "workspace": "acme"}) \
        .status_code == 409
    assert client.post("/api/v1/auth/signup", json={**SIGNUP, "workspace": "demo"}) \
        .status_code == 409
    for bad in ({"workspace": "Has Spaces"}, {"workspace": "-x-"}, {"password": "short"},
                {"email": "not-an-email"}):
        assert client.post("/api/v1/auth/signup", json={**SIGNUP, **bad}).status_code == 422

    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    assert client.post("/api/v1/auth/signup", json=SIGNUP).status_code == 403


def test_signup_is_rate_limited(client):
    codes = [client.post("/api/v1/auth/signup",
                         json={**SIGNUP, "workspace": f"shop-{i}"}).status_code
             for i in range(6)]
    assert codes == [201] * 5 + [429]


def test_admin_manages_the_team(client, two_tenants):
    (acme, users), _ = two_tenants
    admin = auth_headers(client, "acme", "admin@acme.test")
    sup = auth_headers(client, "acme", "supervisor@acme.test")

    new = client.post("/api/v1/users", headers=admin, json={
        "email": "sara@acme.test", "full_name": "Sara", "password": "first-password-1",
        "role": "agent", "team": "billing"}).json()
    r = client.patch(f"/api/v1/users/{new['id']}", headers=admin,
                     json={"role": "supervisor", "team": None})
    assert r.json()["role"] == "supervisor" and r.json()["team"] is None
    assert client.patch(f"/api/v1/users/{new['id']}", headers=sup,
                        json={"role": "admin"}).status_code == 403

    client.patch(f"/api/v1/users/{new['id']}", headers=admin,
                 json={"password": "second-password-2"})
    login = {"tenant": "acme", "email": "sara@acme.test"}
    assert client.post("/api/v1/auth/login",
                       json={**login, "password": "first-password-1"}).status_code == 401
    assert client.post("/api/v1/auth/login",
                       json={**login, "password": "second-password-2"}).status_code == 200

    client.patch(f"/api/v1/users/{new['id']}", headers=admin, json={"is_active": False})
    assert client.post("/api/v1/auth/login",
                       json={**login, "password": "second-password-2"}).status_code == 401

    me = client.get("/api/v1/auth/me", headers=admin).json()
    for change in ({"role": "agent"}, {"is_active": False}):
        assert client.patch(f"/api/v1/users/{me['id']}", headers=admin,
                            json=change).status_code == 409


def test_cannot_edit_users_of_another_workspace(client, two_tenants):
    (_, _), (_, globex_users) = two_tenants
    other = next(iter(globex_users.values()))
    admin = auth_headers(client, "acme", "admin@acme.test")
    assert client.patch(f"/api/v1/users/{other.id}", headers=admin,
                        json={"is_active": False}).status_code == 404
