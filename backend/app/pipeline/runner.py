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
from app.db.enums import InboundStatus, MessageDirection
from app.db.models import InboundEvent, Message, Tenant
from app.db.tenancy import set_tenant
from app.pipeline.actions import ActionsStep
from app.pipeline.classify import ClassifyStep
from app.pipeline.context import PipelineContext, Step
from app.pipeline.draft import DraftStep
from app.pipeline.intake import IntakeStep
from app.pipeline.pii import PIIStep
from app.pipeline.priority import PriorityStep
from app.pipeline.retrieve import RetrieveStep
from app.pipeline.route import RouteStep
from app.pipeline.sensitivity import SensitivityStep

log = logging.getLogger(__name__)

# Steps after intake also run on their own to re-analyse a ticket (see analyse_message).
ANALYSIS_STEPS: list[Step] = [PIIStep(), ClassifyStep(), SensitivityStep(), PriorityStep(),
                              ActionsStep(), RetrieveStep(), DraftStep(), RouteStep()]
DEFAULT_STEPS: list[Step] = [IntakeStep(), *ANALYSIS_STEPS]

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
        current = _run_steps(db, ctx, steps, "inbound_event", event.id)
        event.status = InboundStatus.duplicate if ctx.duplicate else InboundStatus.processed
        event.ticket_id = ctx.ticket.id if ctx.ticket else None
        event.message_id = ctx.message.id if ctx.message else None
        event.processed_at = datetime.now(UTC)
        event.attempts += 1
        event.error = None
        db.commit()
        return ctx
    except _StepFailed as failed:
        db.rollback()
        log.exception("pipeline step %s failed for event %s", failed.step, event_id)
        _mark_failed(db, tenant_id, event_id, failed.step, failed.__cause__)
        raise failed.__cause__ from None
    except Exception as exc:
        db.rollback()
        log.exception("pipeline failed for event %s", event_id)
        _mark_failed(db, tenant_id, event_id, current, exc)
        raise


def _run_steps(db: Session, ctx: PipelineContext, steps: Sequence[Step], entity_type: str,
               entity_id: uuid.UUID) -> str:
    """Run steps in order, auditing each. Raises _StepFailed naming the failing step."""
    for step in steps:
        started = time.perf_counter()
        try:
            result = step.run(db, ctx)
        except Exception as exc:
            raise _StepFailed(step.name) from exc
        audit.record(
            db, event=f"pipeline.{step.name}", entity_type=entity_type, entity_id=entity_id,
            ticket_id=ctx.ticket.id if ctx.ticket else None,
            payload={"outcome": result.outcome,
                     "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                     **result.details},
        )
        if result.stop:
            break
    return "done"


class _StepFailed(Exception):
    def __init__(self, step: str) -> None:
        super().__init__(step)
        self.step = step


def analyse_message(db: Session, tenant_id: uuid.UUID, message_id: uuid.UUID,
                    steps: Sequence[Step] | None = None,
                    allow_auto_send: bool = True) -> PipelineContext | None:
    """Run the analysis steps (PII → classify → sensitivity → priority) on a stored inbound
    message: used for seeded tickets and for re-analysing a ticket on demand."""
    steps = ANALYSIS_STEPS if steps is None else steps
    set_tenant(db, tenant_id)
    message = db.get(Message, message_id)
    if message is None or message.direction != MessageDirection.inbound:
        db.rollback()
        return None
    ticket = message.ticket
    ctx = PipelineContext(tenant_id=tenant_id,
                          settings=load_settings(db.get(Tenant, tenant_id).settings),
                          customer=ticket.customer, ticket=ticket, message=message)
    ctx.data["allow_auto_send"] = allow_auto_send
    ctx.data["inbound_message_count"] = sum(
        1 for m in ticket.messages if m.direction == MessageDirection.inbound)
    try:
        _run_steps(db, ctx, steps, "message", message.id)
        db.commit()
        return ctx
    except _StepFailed as failed:
        db.rollback()
        log.exception("analysis step %s failed for message %s", failed.step, message_id)
        set_tenant(db, tenant_id)
        audit.record(db, event="pipeline.failed", entity_type="message", entity_id=message_id,
                     payload={"step": failed.step,
                              "error": type(failed.__cause__).__name__})
        db.commit()
        raise failed.__cause__ from None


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
