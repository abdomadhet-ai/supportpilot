import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.channels.base import InboundMessage
from app.core.tenant_settings import TenantSettings
from app.db.models import Customer, InboundEvent, Message, Ticket


@dataclass
class PipelineContext:
    """State passed from step to step for one inbound message."""

    tenant_id: uuid.UUID
    settings: TenantSettings
    # None when re-analysing a message that is already stored (no intake step).
    event: InboundEvent | None = None
    inbound: InboundMessage | None = None
    customer: Customer | None = None
    ticket: Ticket | None = None
    message: Message | None = None
    is_new_ticket: bool = False
    duplicate: bool = False
    # Free-form outputs later steps add (classification, retrieval results, draft...).
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class StepResult:
    outcome: str
    details: dict[str, Any] = field(default_factory=dict)
    # True ends the pipeline after this step (duplicate, escalated...).
    stop: bool = False


class Step(Protocol):
    name: str

    def run(self, db: Session, ctx: PipelineContext) -> StepResult: ...
