"""Runs the pipeline steps for one inbound event and audits each step.

All steps run in one database transaction: either the whole message is processed, or nothing
is kept and the event is marked failed (and retried by Celery).
"""

import logging
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.channels.base import InboundMessage
from app.core import audit
from app.core.tenant_settings import load as load_settings
from app.db.enums import InboundStatus
from app.db.models import InboundEvent, Tenant
from app.db.tenancy import set_tenant
from app.pipeline.context import PipelineContext, Step
from app.pipeline.intake import IntakeStep

log = logging.getLogger(__name__)

# Later phases append: pii, classify, sensitivity, priority, retrieve, draft, actions, route.
DEFAULT_STEPS: list[Step] = [IntakeStep()]

PROCESSABLE = (InboundStatus.received, InboundStatus.failed)


def process_inbound_event(
    db: Session, event_id: uuid.UUID, steps: Sequence[Step] | None = None
) -> PipelineContext | None:
    """Process one event. Returns None when there is nothing to do (already processed,
    unknown id, or another worker holds it)."""
    steps = DEFAULT_STEPS if steps is None else steps
    event = db.scalar(
        select(InboundEvent)
        .where(InboundEvent.id == event_id, InboundEvent.status.in_(PROCESSABLE))
        .with_for_update(skip_locked=True)
    )
    if event is None:
        db.rollback()
        return None

    tenant_id = event.tenant_id
    set_tenant(db, tenant_id)
    tenant = db.get(Tenant, tenant_id)
    ctx = PipelineContext(
        tenant_id=tenant_id,
        event=event,
        inbound=InboundMessage.model_validate(event.payload),
        settings=load_settings(tenant.settings),
    )

    current = "setup"
    try:
        for step in steps:
            current = step.name
            started = time.perf_counter()
            result = step.run(db, ctx)
            audit.record(
                db, event=f"pipeline.{step.name}", entity_type="inbound_event",
                entity_id=event.id, ticket_id=ctx.ticket.id if ctx.ticket else None,
                payload={"outcome": result.outcome,
                         "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                         **result.details},
            )
            if result.stop:
                break

        event.status = InboundStatus.duplicate if ctx.duplicate else InboundStatus.processed
        event.ticket_id = ctx.ticket.id if ctx.ticket else None
        event.message_id = ctx.message.id if ctx.message else None
        event.processed_at = datetime.now(UTC)
        event.attempts += 1
        event.error = None
        db.commit()
        return ctx
    except Exception as exc:
        db.rollback()
        log.exception("pipeline step %s failed for event %s", current, event_id)
        _mark_failed(db, tenant_id, event_id, current, exc)
        raise


def _mark_failed(db: Session, tenant_id: uuid.UUID, event_id: uuid.UUID, step: str,
                 exc: Exception) -> None:
    set_tenant(db, tenant_id)
    event = db.get(InboundEvent, event_id)
    if event is None:
        return
    event.status = InboundStatus.failed
    event.attempts += 1
    event.error = f"{step}: {type(exc).__name__}: {exc}"[:2000]
    audit.record(db, event="pipeline.failed", entity_type="inbound_event", entity_id=event_id,
                 payload={"step": step, "error": type(exc).__name__})
    db.commit()
