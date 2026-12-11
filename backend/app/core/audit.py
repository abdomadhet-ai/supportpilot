import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db.enums import ActorType
from app.db.models import AuditLog


def record(
    db: Session,
    *,
    event: str,
    entity_type: str,
    entity_id: uuid.UUID | None = None,
    actor_type: ActorType = ActorType.system,
    actor_user_id: uuid.UUID | None = None,
    ticket_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit entry to the session. The caller commits it with the change it describes."""
    entry = AuditLog(
        event=event,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        ticket_id=ticket_id,
        payload=payload or {},
    )
    if tenant_id is not None:
        entry.tenant_id = tenant_id
    db.add(entry)
    return entry
