import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db.enums import InboundStatus, KBDocStatus
from app.db.models import InboundEvent, KBDocument
from app.db.session import SessionLocal
from app.db.tenancy import set_tenant
from app.kb.indexing import index_document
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
def analyse_message_task(tenant_id: str, message_id: str, allow_auto_send: bool = True) -> str:
    with SessionLocal() as db:
        ctx = analyse_message(db, uuid.UUID(tenant_id), uuid.UUID(message_id),
                              allow_auto_send=allow_auto_send)
    return "skipped" if ctx is None else "analysed"


@celery_app.task(
    name="kb.index_document",
    autoretry_for=(Exception,),
    dont_autoretry_for=(LLMNotConfigured,),
    retry_backoff=True,
    max_retries=MAX_ATTEMPTS - 1,
)
def index_kb_document(tenant_id: str, document_id: str) -> int:
    with SessionLocal() as db:
        set_tenant(db, uuid.UUID(tenant_id))
        doc = db.get(KBDocument, uuid.UUID(document_id))
        if doc is None:
            return 0
        try:
            n = index_document(db, doc)
            db.commit()
            return n
        except LLMNotConfigured:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            set_tenant(db, uuid.UUID(tenant_id))
            doc = db.get(KBDocument, uuid.UUID(document_id))
            doc.status = KBDocStatus.failed
            db.commit()
            raise
