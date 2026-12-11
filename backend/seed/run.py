"""Load demo data. Safe to run many times: it does nothing if the demo tenant exists.

    python -m seed.run            # create demo data if missing
    python -m seed.run --reset    # delete the demo tenant and recreate it
"""

import hashlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import ingest_keys
from app.core.security import hash_password
from app.core.tenant_settings import TenantSettings
from app.db.enums import (
    ActorType,
    ChannelType,
    CustomerTier,
    KBSourceType,
    MessageDirection,
    PolicyMode,
    Priority,
    Role,
)
from app.db.models import (
    ActionPolicy,
    Channel,
    Customer,
    KBDocument,
    Message,
    SLAPolicy,
    Tenant,
    Ticket,
    User,
)
from app.db.session import SessionLocal
from app.db.tenancy import set_tenant
from seed import data

KB_DIR = Path(__file__).parent / "kb"


def _parse_front_matter(text: str) -> tuple[dict, str]:
    meta: dict = {}
    if text.startswith("---"):
        _, header, body = text.split("---", 2)
        for line in header.strip().splitlines():
            key, _, value = line.partition(":")
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                meta[key.strip()] = [v.strip() for v in value[1:-1].split(",") if v.strip()]
            else:
                meta[key.strip()] = value
        return meta, body.strip()
    return meta, text


def seed(db: Session) -> Tenant:
    tenant = Tenant(
        name=data.TENANT["name"],
        slug=data.TENANT["slug"],
        settings=TenantSettings().model_dump(mode="json"),
    )
    db.add(tenant)
    db.flush()
    set_tenant(db, tenant.id)

    password = hash_password(get_settings().seed_password.get_secret_value())
    for u in data.USERS:
        db.add(User(password_hash=password, role=Role(u["role"]), email=u["email"],
                    full_name=u["full_name"], team=u["team"]))

    customers = {}
    for c in data.CUSTOMERS:
        cust = Customer(**{**c, "tier": CustomerTier(c["tier"])})
        db.add(cust)
        customers[c["external_id"]] = cust

    channels = {}
    for ch in data.CHANNELS:
        channel = Channel(type=ChannelType(ch["type"]), name=ch["name"])
        db.add(channel)
        channels[ch["type"]] = channel

    for tier, by_priority in data.SLA.items():
        for priority, (first, resolution) in by_priority.items():
            db.add(SLAPolicy(customer_tier=CustomerTier(tier), priority=Priority(priority),
                             first_response_minutes=first, resolution_minutes=resolution))

    for p in data.ACTION_POLICIES:
        db.add(ActionPolicy(tool=p["tool"], mode=PolicyMode(p["mode"]), limits=p["limits"]))

    for path in sorted(KB_DIR.glob("*.md")):
        meta, body = _parse_front_matter(path.read_text(encoding="utf-8"))
        db.add(KBDocument(
            title=meta.get("title", path.stem),
            source_type=KBSourceType.upload,
            source_uri=f"seed/kb/{path.name}",
            mime_type="text/markdown",
            language=meta.get("language"),
            tags=meta.get("tags", []),
            raw_text=body,
            content_hash=hashlib.sha256(body.encode()).hexdigest(),
        ))
    db.flush()

    now = datetime.now(UTC)
    for i, t in enumerate(data.TICKETS):
        created = now - timedelta(minutes=30 * (len(data.TICKETS) - i))
        ticket = Ticket(
            customer_id=customers[t["customer"]].id,
            channel_id=channels[t["channel"]].id,
            subject=t["subject"],
            thread_key=t["thread_key"],
            created_at=created,
        )
        db.add(ticket)
        db.flush()
        for j, body in enumerate(t["messages"]):
            db.add(Message(
                ticket_id=ticket.id,
                direction=MessageDirection.inbound,
                author_type=ActorType.customer,
                body=body,
                dedup_hash=hashlib.sha256(f"{ticket.id}:{j}:{body}".encode()).hexdigest(),
                created_at=created + timedelta(minutes=5 * j),
            ))
    return tenant


def ensure_ingest_keys(db: Session, tenant: Tenant) -> None:
    """Give demo channels the development ingest key from SEED_INGEST_KEY if they have none."""
    set_tenant(db, tenant.id)
    key = get_settings().seed_ingest_key.get_secret_value()
    for channel in db.scalars(select(Channel).order_by(Channel.name)):
        if not channel.config.get(ingest_keys.CONFIG_FIELD):
            ingest_keys.set_key(channel, key)
        print(f"  channel {channel.type.value:8} POST /api/v1/ingest/{channel.id}")
    db.commit()


def main() -> None:
    reset = "--reset" in sys.argv
    with SessionLocal() as db:
        existing = db.scalar(select(Tenant).where(Tenant.slug == data.TENANT["slug"]))
        if existing and not reset:
            print("Demo tenant already exists (use --reset to recreate). Ingest endpoints:")
            ensure_ingest_keys(db, existing)
            return
        if existing:
            db.execute(delete(Tenant).where(Tenant.id == existing.id))
            db.commit()
        tenant = seed(db)
        db.commit()
        print(f"Seeded tenant '{tenant.slug}' ({tenant.id}). "
              f"Log in as admin@demo.test with SEED_PASSWORD. Ingest endpoints "
              f"(header X-Ingest-Key = SEED_INGEST_KEY):")
        ensure_ingest_keys(db, tenant)


if __name__ == "__main__":
    main()
