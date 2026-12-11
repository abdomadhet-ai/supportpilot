"""Agent-facing ticket API: inbox, ticket view, replies, escalation, assignment, status."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Numeric, case, cast, func, nulls_last, or_, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.deps import any_staff
from app.core.replies import send_reply
from app.db.enums import (
    ActionStatus,
    ActorType,
    Category,
    ChannelType,
    CustomerTier,
    MessageDirection,
    Priority,
    ReplyStatus,
    Sentiment,
    TicketStatus,
)
from app.db.models import (
    Action,
    AuditLog,
    Channel,
    Classification,
    Customer,
    Escalation,
    Message,
    SuggestedReply,
    Ticket,
    User,
)
from app.db.session import get_db
from app.workers import enqueue

router = APIRouter(prefix="/tickets", tags=["tickets"])

OPEN_STATUSES = [TicketStatus.new, TicketStatus.open, TicketStatus.pending_approval,
                 TicketStatus.escalated, TicketStatus.pending_customer]
PRIORITY_ORDER = case({Priority.urgent: 4, Priority.high: 3, Priority.medium: 2,
                       Priority.low: 1}, value=Ticket.priority, else_=0)
SLA_AT_RISK = timedelta(minutes=30)


# --- schemas ----------------------------------------------------------------------------

class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    external_id: str
    name: str
    email: str | None
    phone: str | None
    tier: CustomerTier
    language: str | None
    attributes: dict


class TicketSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    subject: str | None
    status: TicketStatus
    category: Category | None
    priority: Priority | None
    sentiment: Sentiment | None
    language: str | None
    team: str | None
    assignee_id: uuid.UUID | None
    channel_type: ChannelType
    customer_name: str
    customer_tier: CustomerTier
    sla_first_response_due_at: datetime | None
    sla_resolution_due_at: datetime | None
    first_response_at: datetime | None
    sla_state: str  # ok | at_risk | breached | met | none
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    direction: MessageDirection
    author_type: ActorType
    author_user_id: uuid.UUID | None
    body: str
    attachments: list
    created_at: datetime


class ClassificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    category: Category
    sentiment: Sentiment
    language: str
    intent: str
    is_sensitive: bool
    sensitivity_reasons: list[str]
    priority: Priority | None
    priority_reason: str | None
    confidence: float
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: int
    created_at: datetime


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    body: str
    citations: list[dict]
    confidence: float
    status: ReplyStatus
    final_body: str | None
    model: str
    created_at: datetime


class EscalationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    reason_code: str
    reason_detail: str | None
    summary: str | None
    team: str | None
    resolved_at: datetime | None
    created_at: datetime


class ActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    ticket_id: uuid.UUID
    tool: str
    inputs: dict
    outputs: dict | None
    status: ActionStatus
    policy_decision: str
    policy_reason: str | None
    requested_by_type: ActorType
    approved_by_user_id: uuid.UUID | None
    executed_at: datetime | None
    error: str | None
    created_at: datetime


class Usage(BaseModel):
    llm_calls: int
    tokens: int
    cost_usd: float
    llm_latency_ms: int


class TicketDetail(TicketSummary):
    priority_reason: str | None
    usage: Usage
    customer: CustomerOut
    messages: list[MessageOut]
    classification: ClassificationOut | None
    suggested_reply: ReplyOut | None
    escalations: list[EscalationOut]
    actions: list[ActionOut]


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)
    suggested_reply_id: uuid.UUID | None = None


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)


class EscalateIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)
    team: str | None = Field(default=None, max_length=64)


class AssignIn(BaseModel):
    user_id: uuid.UUID | None


class StatusIn(BaseModel):
    status: TicketStatus


# --- helpers ----------------------------------------------------------------------------

def sla_state(t: Ticket, now: datetime) -> str:
    if t.sla_first_response_due_at is None:
        return "none"
    if t.first_response_at is not None:
        return "met" if t.first_response_at <= t.sla_first_response_due_at else "breached"
    if now > t.sla_first_response_due_at:
        return "breached"
    if now > t.sla_first_response_due_at - SLA_AT_RISK:
        return "at_risk"
    return "ok"


def _summary(t: Ticket, now: datetime) -> dict:
    return {**{f: getattr(t, f) for f in TicketSummary.model_fields
               if hasattr(t, f) and f not in ("channel_type", "customer_name", "customer_tier",
                                              "sla_state")},
            "channel_type": t.channel.type, "customer_name": t.customer.name,
            "customer_tier": t.customer.tier, "sla_state": sla_state(t, now)}


def get_ticket(db: Session, ticket_id: uuid.UUID) -> Ticket:
    t = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return t


def _detail(db: Session, t: Ticket) -> TicketDetail:
    now = datetime.now(UTC)
    cls = db.scalar(select(Classification).where(Classification.ticket_id == t.id)
                    .order_by(Classification.created_at.desc()).limit(1))
    draft = db.scalar(select(SuggestedReply).where(SuggestedReply.ticket_id == t.id,
                                                   SuggestedReply.status == ReplyStatus.draft)
                      .order_by(SuggestedReply.created_at.desc()).limit(1))
    p = AuditLog.payload
    calls, tokens, cost, latency = db.execute(
        select(func.count(), func.coalesce(func.sum(cast(p["tokens"].astext, Numeric)), 0),
               func.coalesce(func.sum(cast(p["cost_usd"].astext, Numeric)), 0),
               func.coalesce(func.sum(cast(p["latency_ms"].astext, Numeric)), 0))
        .where(AuditLog.ticket_id == t.id, p.has_key("tokens"))).one()
    return TicketDetail.model_validate({
        **_summary(t, now),
        "priority_reason": t.priority_reason,
        "usage": {"llm_calls": calls, "tokens": int(tokens), "cost_usd": float(cost),
                  "llm_latency_ms": int(latency)},
        "customer": CustomerOut.model_validate(t.customer),
        "messages": [MessageOut.model_validate(m) for m in t.messages],
        "classification": ClassificationOut.model_validate(cls) if cls else None,
        "suggested_reply": ReplyOut.model_validate(draft) if draft else None,
        "escalations": [EscalationOut.model_validate(e) for e in db.scalars(
            select(Escalation).where(Escalation.ticket_id == t.id)
            .order_by(Escalation.created_at))],
        "actions": [ActionOut.model_validate(a) for a in db.scalars(
            select(Action).where(Action.ticket_id == t.id).order_by(Action.created_at))],
    })


# --- routes -----------------------------------------------------------------------------

@router.get("", response_model=list[TicketSummary])
def inbox(
    status_: list[TicketStatus] | None = Query(default=None, alias="status"),
    priority: list[Priority] | None = Query(default=None),
    category: list[Category] | None = Query(default=None),
    channel: list[ChannelType] | None = Query(default=None),
    team: str | None = None,
    assignee: str | None = Query(default=None, description="'me', 'none' or a user id"),
    sla: str | None = Query(default=None, pattern="^(at_risk|breached)$"),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(any_staff),
    db: Session = Depends(get_db),
):
    now = datetime.now(UTC)
    query = select(Ticket).join(Customer, Customer.id == Ticket.customer_id) \
        .join(Channel, Channel.id == Ticket.channel_id)
    query = query.where(Ticket.status.in_(status_ or OPEN_STATUSES))
    if priority:
        query = query.where(Ticket.priority.in_(priority))
    if category:
        query = query.where(Ticket.category.in_(category))
    if channel:
        query = query.where(Channel.type.in_(channel))
    if team:
        query = query.where(Ticket.team == team)
    if assignee == "me":
        query = query.where(Ticket.assignee_id == user.id)
    elif assignee == "none":
        query = query.where(Ticket.assignee_id.is_(None))
    elif assignee:
        try:
            query = query.where(Ticket.assignee_id == uuid.UUID(assignee))
        except ValueError:
            raise HTTPException(422, "assignee must be 'me', 'none' or a user id") from None
    if sla:
        due = Ticket.sla_first_response_due_at
        query = query.where(Ticket.first_response_at.is_(None), due.is_not(None))
        query = query.where(due < now) if sla == "breached" else \
            query.where(due >= now, due < now + SLA_AT_RISK)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Ticket.subject.ilike(like), Customer.name.ilike(like),
                                Customer.email.ilike(like)))
    query = query.order_by(PRIORITY_ORDER.desc(), nulls_last(Ticket.sla_first_response_due_at),
                           Ticket.created_at).limit(limit).offset(offset)
    return [TicketSummary.model_validate(_summary(t, now)) for t in db.scalars(query)]


@router.get("/counts")
def counts(user: User = Depends(any_staff), db: Session = Depends(get_db)) -> dict:
    rows = db.execute(select(Ticket.status, func.count()).group_by(Ticket.status)).all()
    return {s.value: n for s, n in rows}


@router.get("/{ticket_id}", response_model=TicketDetail)
def ticket_detail(ticket_id: uuid.UUID, _: User = Depends(any_staff),
                  db: Session = Depends(get_db)):
    return _detail(db, get_ticket(db, ticket_id))


@router.post("/{ticket_id}/reply", response_model=TicketDetail)
def reply(ticket_id: uuid.UUID, body: ReplyIn, user: User = Depends(any_staff),
          db: Session = Depends(get_db)):
    """Send a reply: the AI draft as is, an edited draft, or the agent's own text."""
    t = get_ticket(db, ticket_id)
    if t.status == TicketStatus.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ticket is closed")
    suggestion = None
    if body.suggested_reply_id:
        suggestion = db.scalar(select(SuggestedReply).where(
            SuggestedReply.id == body.suggested_reply_id, SuggestedReply.ticket_id == t.id))
        if suggestion is None or suggestion.status != ReplyStatus.draft:
            raise HTTPException(status.HTTP_409_CONFLICT, "Draft is no longer available")
    send_reply(db, t, body.body, actor_type=ActorType.user, actor_user_id=user.id,
               suggestion=suggestion)
    if t.status == TicketStatus.escalated:
        t.status = TicketStatus.pending_customer
    if t.assignee_id is None:
        t.assignee_id = user.id
    db.commit()
    return _detail(db, t)


@router.post("/{ticket_id}/regenerate", status_code=status.HTTP_202_ACCEPTED)
def regenerate(ticket_id: uuid.UUID, user: User = Depends(any_staff),
               db: Session = Depends(get_db)) -> dict:
    t = get_ticket(db, ticket_id)
    latest = db.scalar(select(Message).where(Message.ticket_id == t.id,
                                             Message.direction == MessageDirection.inbound)
                       .order_by(Message.created_at.desc()).limit(1))
    if latest is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No customer message to answer")
    audit.record(db, event="reply.regenerate_requested", entity_type="ticket", entity_id=t.id,
                 ticket_id=t.id, actor_type=ActorType.user, actor_user_id=user.id)
    db.commit()
    enqueue.enqueue_analysis(t.tenant_id, latest.id, allow_auto_send=False)
    return {"status": "queued"}


@router.post("/{ticket_id}/notes", response_model=TicketDetail)
def add_note(ticket_id: uuid.UUID, body: NoteIn, user: User = Depends(any_staff),
             db: Session = Depends(get_db)):
    t = get_ticket(db, ticket_id)
    db.add(Message(ticket_id=t.id, direction=MessageDirection.internal_note,
                   author_type=ActorType.user, author_user_id=user.id, body=body.body))
    db.commit()
    db.refresh(t)
    return _detail(db, t)


@router.post("/{ticket_id}/escalate", response_model=TicketDetail)
def escalate(ticket_id: uuid.UUID, body: EscalateIn, user: User = Depends(any_staff),
             db: Session = Depends(get_db)):
    from app.core.tenant_settings import load
    from app.db.models import Tenant

    t = get_ticket(db, ticket_id)
    team = body.team or load(db.get(Tenant, t.tenant_id).settings).escalation_team
    esc = Escalation(ticket_id=t.id, reason_code="manual", reason_detail=body.reason,
                     summary=body.reason, team=team)
    db.add(esc)
    t.status, t.team = TicketStatus.escalated, team
    db.flush()
    audit.record(db, event="ticket.escalated", entity_type="escalation", entity_id=esc.id,
                 ticket_id=t.id, actor_type=ActorType.user, actor_user_id=user.id,
                 payload={"reasons": {"manual": "user"}, "team": team})
    db.commit()
    return _detail(db, t)


@router.post("/{ticket_id}/assign", response_model=TicketDetail)
def assign(ticket_id: uuid.UUID, body: AssignIn, user: User = Depends(any_staff),
           db: Session = Depends(get_db)):
    t = get_ticket(db, ticket_id)
    if body.user_id is not None and db.scalar(
            select(User.id).where(User.id == body.user_id, User.is_active.is_(True))) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown user")
    t.assignee_id = body.user_id
    audit.record(db, event="ticket.assigned", entity_type="ticket", entity_id=t.id,
                 ticket_id=t.id, actor_type=ActorType.user, actor_user_id=user.id,
                 payload={"assignee_id": str(body.user_id) if body.user_id else None})
    db.commit()
    return _detail(db, t)


@router.post("/{ticket_id}/status", response_model=TicketDetail)
def set_status(ticket_id: uuid.UUID, body: StatusIn, user: User = Depends(any_staff),
               db: Session = Depends(get_db)):
    t = get_ticket(db, ticket_id)
    old = t.status
    t.status = body.status
    now = datetime.now(UTC)
    if body.status in (TicketStatus.resolved, TicketStatus.closed):
        t.resolved_at = t.resolved_at or now
        for esc in db.scalars(select(Escalation).where(Escalation.ticket_id == t.id,
                                                       Escalation.resolved_at.is_(None))):
            esc.resolved_at = now
    audit.record(db, event="ticket.status_changed", entity_type="ticket", entity_id=t.id,
                 ticket_id=t.id, actor_type=ActorType.user, actor_user_id=user.id,
                 payload={"from": old.value, "to": body.status.value})
    db.commit()
    return _detail(db, t)
