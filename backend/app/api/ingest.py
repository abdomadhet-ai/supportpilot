"""Public ingest endpoint. It only validates, stores and enqueues: no processing here.

    POST /api/v1/ingest/{channel_id}
    X-Ingest-Key: spk_...
    <provider JSON for that channel type>
"""

import hashlib
import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.channels.base import InboundMessage
from app.channels.registry import get_adapter
from app.config import get_settings
from app.core import ingest_keys
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.db.enums import InboundStatus
from app.db.models import Channel, InboundEvent
from app.db.session import get_db
from app.db.tenancy import set_tenant
from app.workers import enqueue

router = APIRouter(prefix="/ingest", tags=["ingest"])

DEFAULT_CHANNEL_LIMIT_PER_MIN = 120
IP_LIMIT_PER_MIN = 600
# Without a provider message id, identical text from the same sender in the same thread
# within this window counts as one message (double-submits, webhook retries).
DEDUP_WINDOW_SECONDS = 600


class IngestResponse(BaseModel):
    event_id: uuid.UUID
    duplicate: bool


def dedup_key(channel_id: uuid.UUID, msg: InboundMessage) -> str:
    if msg.external_message_id:
        basis = f"{channel_id}|id|{msg.external_message_id}"
    else:
        c = msg.customer
        who = c.external_id or (c.email or "").lower() or c.phone or ""
        bucket = int(msg.received_at.timestamp() // DEDUP_WINDOW_SECONDS)
        basis = f"{channel_id}|{who}|{msg.thread_key or ''}|{msg.body.strip()}|{bucket}"
    return hashlib.sha256(basis.encode()).hexdigest()


@router.post("/{channel_id}", response_model=IngestResponse,
             status_code=status.HTTP_202_ACCEPTED)
def ingest(
    channel_id: uuid.UUID,
    request: Request,
    raw: dict[str, Any] = Body(...),
    x_ingest_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> IngestResponse:
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(f"ip:{client_ip}", IP_LIMIT_PER_MIN):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests")

    channel = db.get(Channel, channel_id)
    # Same answer for unknown channel and wrong key: do not reveal which channel ids exist.
    if channel is None or not channel.is_active or not ingest_keys.verify(channel, x_ingest_key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid channel or ingest key")
    set_tenant(db, channel.tenant_id)

    limit = int(channel.config.get("rate_limit_per_minute", DEFAULT_CHANNEL_LIMIT_PER_MIN))
    if not limiter.allow(f"channel:{channel.id}", limit):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Channel rate limit exceeded")

    adapter = get_adapter(channel.type)
    if adapter is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Channel type '{channel.type}' has no adapter yet")
    try:
        msg = adapter.parse(raw)
    except ValidationError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            e.errors(include_url=False, include_context=False, include_input=False),
        ) from None
    if len(msg.body) > get_settings().max_message_chars:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Message body is too long")

    key = dedup_key(channel.id, msg)
    existing = db.scalar(select(InboundEvent.id).where(InboundEvent.dedup_key == key))
    if existing:
        return IngestResponse(event_id=existing, duplicate=True)

    event = InboundEvent(
        channel_id=channel.id,
        dedup_key=key,
        payload=msg.model_dump(mode="json"),
        status=InboundStatus.received,
    )
    db.add(event)
    try:
        db.commit()
    except IntegrityError:  # the same message arrived concurrently
        db.rollback()
        existing = db.scalar(select(InboundEvent.id).where(InboundEvent.dedup_key == key))
        return IngestResponse(event_id=existing, duplicate=True)

    enqueue.enqueue_inbound(event.id)
    return IngestResponse(event_id=event.id, duplicate=False)
