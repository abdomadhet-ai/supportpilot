"""Step 1: clean the text, drop duplicates, find or create the customer and the ticket,
and store the message on that ticket."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import audit
from app.db.enums import (
    ActorType,
    ChannelType,
    CustomerTier,
    MessageDirection,
    TicketStatus,
)
from app.db.models import Customer, Message, Ticket
from app.pipeline.context import PipelineContext, StepResult
from app.pipeline.normalize import clean_body, normalize_phone, normalize_subject

# An email reply that lost its threading headers still joins a ticket with the same subject
# from the same customer if that ticket was active this recently.
SUBJECT_MATCH_WINDOW = timedelta(days=7)
REOPENABLE = {TicketStatus.resolved, TicketStatus.pending_customer}


def lock_sender(db: Session, ctx: PipelineContext) -> None:
    """Serialize messages from the same sender across workers until this transaction ends,
    so two messages arriving together cannot create two customers or two tickets."""
    ref = ctx.inbound.customer
    who = ref.external_id or (ref.email or "").lower() or normalize_phone(ref.phone) or ""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
               {"k": f"{ctx.tenant_id}:{who}"})


def resolve_customer(db: Session, ctx: PipelineContext) -> tuple[Customer, bool]:
    ref = ctx.inbound.customer
    phone = normalize_phone(ref.phone)
    customer = None
    if ref.external_id:
        customer = db.scalar(select(Customer).where(Customer.external_id == ref.external_id))
    if customer is None and ref.email:
        customer = db.scalar(
            select(Customer).where(func.lower(Customer.email) == ref.email.lower()).limit(1)
        )
    if customer is None and phone:
        customer = db.scalar(select(Customer).where(Customer.phone == phone).limit(1))

    if customer is not None:
        # Fill in details we did not have; never overwrite what is there.
        customer.email = customer.email or (ref.email.lower() if ref.email else None)
        customer.phone = customer.phone or phone
        return customer, False

    customer = Customer(
        external_id=ref.external_id or f"auto-{uuid.uuid4().hex[:12]}",
        name=ref.name or ref.email or phone or "Unknown",
        email=ref.email.lower() if ref.email else None,
        phone=phone,
        tier=CustomerTier.standard,
    )
    db.add(customer)
    db.flush()
    return customer, True


def find_ticket(db: Session, ctx: PipelineContext, customer: Customer) -> Ticket | None:
    msg = ctx.inbound
    channel_id = ctx.event.channel_id
    not_closed = Ticket.status != TicketStatus.closed

    # 1. A message we already have is the one this replies to (email In-Reply-To/References).
    if msg.related_message_ids:
        t = db.scalar(
            select(Ticket).join(Message, Message.ticket_id == Ticket.id)
            .where(Message.external_message_id.in_(msg.related_message_ids), not_closed)
            .order_by(Ticket.created_at.desc()).limit(1)
        )
        if t:
            return t

    # 2. Same conversation id on the same channel.
    if msg.thread_key:
        t = db.scalar(
            select(Ticket)
            .where(Ticket.channel_id == channel_id, Ticket.thread_key == msg.thread_key,
                   not_closed)
            .order_by(Ticket.created_at.desc()).limit(1)
        )
        if t:
            return t

    # 3. Email reply without usable headers: same customer, same subject, recently active.
    if msg.channel_type == ChannelType.email and msg.related_message_ids and msg.subject:
        subject = normalize_subject(msg.subject)
        since = datetime.now(UTC) - SUBJECT_MATCH_WINDOW
        candidates = db.scalars(
            select(Ticket).where(Ticket.customer_id == customer.id, not_closed,
                                 Ticket.updated_at >= since)
            .order_by(Ticket.updated_at.desc()).limit(20)
        )
        for t in candidates:
            if normalize_subject(t.subject) == subject:
                return t
    return None


class IntakeStep:
    name = "intake"

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        lock_sender(db, ctx)
        key = ctx.event.dedup_key
        if db.scalar(select(Message.id).where(Message.dedup_hash == key)):
            ctx.duplicate = True
            return StepResult("duplicate", stop=True)

        body = clean_body(ctx.inbound.body, strip_quotes=ctx.inbound.channel_type
                          == ChannelType.email)
        customer, new_customer = resolve_customer(db, ctx)
        ticket = find_ticket(db, ctx, customer)
        reopened = False

        if ticket is None:
            ticket = Ticket(
                customer_id=customer.id,
                channel_id=ctx.event.channel_id,
                subject=ctx.inbound.subject or body[:120],
                thread_key=ctx.inbound.thread_key,
                status=TicketStatus.new,
            )
            db.add(ticket)
            db.flush()
            ctx.is_new_ticket = True
        elif ticket.status in REOPENABLE:
            reopened = ticket.status == TicketStatus.resolved
            ticket.status = TicketStatus.open
            ticket.resolved_at = None

        message = Message(
            ticket_id=ticket.id,
            direction=MessageDirection.inbound,
            author_type=ActorType.customer,
            body=body,
            external_message_id=ctx.inbound.external_message_id,
            dedup_hash=key,
            attachments=[a.model_dump(mode="json") for a in ctx.inbound.attachments],
        )
        db.add(message)
        ticket.updated_at = datetime.now(UTC)
        db.flush()

        if new_customer:
            audit.record(db, event="customer.created", entity_type="customer",
                         entity_id=customer.id, ticket_id=ticket.id)
        if ctx.is_new_ticket:
            audit.record(db, event="ticket.created", entity_type="ticket",
                         entity_id=ticket.id, ticket_id=ticket.id,
                         payload={"channel": ctx.inbound.channel_type.value})
        if reopened:
            audit.record(db, event="ticket.reopened", entity_type="ticket",
                         entity_id=ticket.id, ticket_id=ticket.id,
                         payload={"reason": "customer replied"})

        ctx.customer, ctx.ticket, ctx.message = customer, ticket, message
        inbound_count = db.scalar(
            select(func.count()).select_from(Message)
            .where(Message.ticket_id == ticket.id,
                   Message.direction == MessageDirection.inbound)
        )
        # Used by the escalation rules in phase 3 (repeat contact).
        ctx.data["inbound_message_count"] = inbound_count
        return StepResult(
            "new_ticket" if ctx.is_new_ticket else "appended",
            details={"ticket_id": str(ticket.id), "message_id": str(message.id),
                     "new_customer": new_customer, "reopened": reopened,
                     "inbound_message_count": inbound_count},
        )
