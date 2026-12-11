import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db.enums import InboundStatus
from app.db.models import InboundEvent
from app.db.session import SessionLocal
from app.llm.base import LLMNotConfigured
from app.pipeline.runner import analyse_message, process_inbound_event
from app.workers.celery_app import celery_app

STALE_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 5


@celery_app.task(
    name="pipeline.process_inbound",
    autoretry_for=(Exception,),
    dont_autoretry_for=(LLMNotConfigured,),  # needs a config change, not a retry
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


@celery_app.task(
    name="pipeline.analyse_message",
    autoretry_for=(Exception,),
    dont_autoretry_for=(LLMNotConfigured,),
    retry_backoff=True,
    max_retries=MAX_ATTEMPTS - 1,
)
def analyse_message_task(tenant_id: str, message_id: str) -> str:
    with SessionLocal() as db:
        ctx = analyse_message(db, uuid.UUID(tenant_id), uuid.UUID(message_id))
    return "skipped" if ctx is None else "analysed"
