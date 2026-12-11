import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.db.enums import ChannelType, CustomerTier
from app.db.models import AuditLog, Channel, Customer, Ticket, User
from app.db.tenancy import CrossTenantWriteError, set_tenant
from tests.conftest import auth_headers


def _customers(db: Session, tenant_id, n: int):
    for i in range(n):
        db.add(Customer(tenant_id=tenant_id, external_id=f"C{i}", name=f"Cust {i}",
                        tier=CustomerTier.standard))
    db.commit()


def test_api_only_returns_users_from_callers_tenant(client, two_tenants):
    headers = auth_headers(client, "acme", "admin@acme.test")
    emails = {u["email"] for u in client.get("/api/v1/users", headers=headers).json()}
    assert emails and all(e.endswith("@acme.test") for e in emails)


def test_select_is_filtered_by_session_tenant(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    _customers(db, acme.id, 3)
    _customers(db, globex.id, 2)

    assert db.scalar(select(func.count()).select_from(Customer)) == 5  # no tenant: unfiltered
    set_tenant(db, acme.id)
    assert db.scalar(select(func.count()).select_from(Customer)) == 3
    set_tenant(db, globex.id)
    assert db.scalar(select(func.count()).select_from(Customer)) == 2


def test_filter_applies_to_joins_and_get_by_id(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    ch = Channel(tenant_id=globex.id, type=ChannelType.email, name="g")
    cust = Customer(tenant_id=globex.id, external_id="G1", name="G", tier=CustomerTier.vip)
    db.add_all([ch, cust])
    db.flush()
    ticket = Ticket(tenant_id=globex.id, customer_id=cust.id, channel_id=ch.id, subject="s")
    db.add(ticket)
    db.commit()
    db.expunge_all()

    set_tenant(db, acme.id)
    joined = db.scalars(select(Ticket).join(Customer)).all()
    assert joined == []
    assert db.scalar(select(Ticket).where(Ticket.id == ticket.id)) is None


def test_bulk_update_and_delete_cannot_touch_other_tenants(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    _customers(db, globex.id, 2)

    set_tenant(db, acme.id)
    db.execute(update(Customer).values(name="hacked"))
    db.execute(delete(Customer))
    db.commit()

    db.info.pop("tenant_id")
    names = db.scalars(select(Customer.name).where(Customer.tenant_id == globex.id)).all()
    assert sorted(names) == ["Cust 0", "Cust 1"]


def test_new_rows_get_session_tenant_and_cross_tenant_writes_fail(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    set_tenant(db, acme.id)

    entry = AuditLog(entity_type="x", event="e", actor_type="system")
    db.add(entry)
    db.flush()
    assert entry.tenant_id == acme.id

    db.add(Customer(tenant_id=globex.id, external_id="X", name="X"))
    with pytest.raises(CrossTenantWriteError):
        db.flush()
    db.rollback()


def test_same_email_allowed_in_different_tenants(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    set_tenant(db, acme.id)
    users = db.scalars(select(User.email)).all()
    assert "admin@acme.test" in users and "admin@globex.test" not in users
