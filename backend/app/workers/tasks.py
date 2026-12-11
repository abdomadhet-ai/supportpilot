import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db.enums import InboundStatus
from app.db.models import InboundEvent
from app.db.session import SessionLocal
from app.pipeline.runner import process_inbound_event
from app.workers.celery_app import celery_app

STALE_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 5


@celery_app.task(
    name="pipeline.process_inbound",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=MAX_ATTEMPTS - 1,
)
def process_inbound(event_id: str) -> str:
    with SessionLocal() as db:
        ctx = process_inbound_event(db, uuid.UUID(event_id))
    if ctx is None:
        return "skipped"
    return "duplicate" if ctx.duplicate else "processed"


@celery_app.task(name="pipeline.requeue_stale", autoretry_for=(OperationalError,))
def requeue_stale() -> int:
    """Re-enqueue events that were saved but never queued (e.g. Redis was down)."""
    cutoff = datetime.now(UTC) - STALE_AFTER
    with SessionLocal() as db:
        ids = db.scalars(
            select(InboundEvent.id)
            .where(InboundEvent.status == InboundStatus.received,
                   InboundEvent.created_at < cutoff)
            .order_by(InboundEvent.created_at).limit(500)
        ).all()
    for event_id in ids:
        process_inbound.delay(str(event_id))
    return len(ids)
