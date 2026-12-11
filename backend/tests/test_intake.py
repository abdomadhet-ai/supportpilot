"""The worker side: an inbound event becomes a message on the right ticket."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.ingest import dedup_key
from app.channels.registry import get_adapter
from app.db.enums import ChannelType, CustomerTier, InboundStatus, TicketStatus
from app.db.models import AuditLog, Customer, InboundEvent, Message, Ticket
from app.db.tenancy import set_tenant
from app.pipeline.context import StepResult
from app.pipeline.intake import IntakeStep
from app.pipeline.runner import process_inbound_event
from tests.conftest import make_channel


@pytest.fixture
def acme(two_tenants):
    (tenant, _), _ = two_tenants
    return tenant


def receive(db: Session, channel, raw: dict, steps=None):
    """What the ingest API + worker do, minus HTTP and Celery."""
    msg = get_adapter(channel.type).parse(raw)
    event = InboundEvent(tenant_id=channel.tenant_id, channel_id=channel.id,
                         dedup_key=dedup_key(channel.id, msg),
                         payload=msg.model_dump(mode="json"))
    db.add(event)
    db.commit()
    ctx = process_inbound_event(db, event.id, steps)
    db.info.pop("tenant_id", None)
    return event, ctx


def mail(mid, text, **kw):
    return {"message_id": mid, "from_email": kw.pop("sender", "ahmed@example.com"),
            "subject": kw.pop("subject", "Order late"), "text": text, **kw}


def count(db, model, tenant):
    set_tenant(db, tenant.id)
    n = db.scalar(select(func.count()).select_from(model))
    db.info.pop("tenant_id")
    return n


def test_first_message_creates_customer_ticket_and_message(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    event, ctx = receive(db, ch, mail("<a1@m>", "Where is my order?\n\n> quoted"),
                         steps=[IntakeStep()])

    assert ctx.is_new_ticket and not ctx.duplicate
    assert ctx.ticket.status == TicketStatus.new
    assert ctx.ticket.subject == "Order late"
    assert ctx.message.body == "Where is my order?"
    assert ctx.customer.email == "ahmed@example.com"
    assert ctx.customer.tier == CustomerTier.standard
    db.refresh(event)
    assert event.status == InboundStatus.processed
    assert event.ticket_id == ctx.ticket.id and event.message_id == ctx.message.id

    set_tenant(db, acme.id)
    events = set(db.scalars(select(AuditLog.event)))
    assert {"customer.created", "ticket.created", "pipeline.intake"} <= events


def test_existing_customer_matched_by_email_case_insensitive(db, acme):
    db.add(Customer(tenant_id=acme.id, external_id="C-9", name="Ahmed",
                    email="ahmed@example.com", tier=CustomerTier.vip))
    db.commit()
    ch, _ = make_channel(db, acme, ChannelType.email)
    _, ctx = receive(db, ch, mail("<a1@m>", "hi", sender="AHMED@Example.com"))
    assert ctx.customer.external_id == "C-9" and ctx.customer.tier == CustomerTier.vip
    assert count(db, Customer, acme) == 1


def test_customer_matched_by_phone_in_another_format(db, acme):
    db.add(Customer(tenant_id=acme.id, external_id="C-7", name="Mona", phone="+201001234567"))
    db.commit()
    ch, _ = make_channel(db, acme, ChannelType.api)
    _, ctx = receive(db, ch, {"customer": {"phone": "+20 100 123 4567"}, "text": "hi"})
    assert ctx.customer.external_id == "C-7"


def test_email_reply_joins_ticket_via_references(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    _, first = receive(db, ch, mail("<a1@m>", "Where is my order?"))
    _, reply = receive(db, ch, mail("<a2@m>", "Any update?", subject="Re: Order late",
                                    in_reply_to="<a1@m>", references="<a1@m>"))
    assert reply.ticket.id == first.ticket.id and not reply.is_new_ticket
    assert reply.data["inbound_message_count"] == 2


def test_reply_to_a_later_message_finds_ticket_even_without_root(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    _, first = receive(db, ch, mail("<a1@m>", "one"))
    receive(db, ch, mail("<a2@m>", "two", in_reply_to="<a1@m>", references="<a1@m>"))
    # Client dropped References; only In-Reply-To points at the second message.
    _, third = receive(db, ch, mail("<a3@m>", "three", in_reply_to="<a2@m>"))
    assert third.ticket.id == first.ticket.id


def test_reply_with_unknown_headers_falls_back_to_subject(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    _, first = receive(db, ch, mail("<a1@m>", "one", subject="Refund for ORD-1"))
    _, reply = receive(db, ch, mail("<z9@m>", "two", subject="RE: Refund for ORD-1",
                                    in_reply_to="<lost@m>"))
    assert reply.ticket.id == first.ticket.id


def test_same_subject_without_reply_headers_is_a_new_ticket(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    _, first = receive(db, ch, mail("<a1@m>", "one"))
    _, second = receive(db, ch, mail("<b1@m>", "a new problem"))
    assert second.ticket.id != first.ticket.id


def test_webchat_session_threads_and_other_session_is_new(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.webchat)
    v = {"email": "a@example.com"}
    _, a = receive(db, ch, {"session_id": "s1", "visitor": v, "text": "hi"})
    _, b = receive(db, ch, {"session_id": "s1", "visitor": v, "text": "are you there?"})
    _, c = receive(db, ch, {"session_id": "s2", "visitor": v, "text": "new chat"})
    assert a.ticket.id == b.ticket.id != c.ticket.id
    assert count(db, Customer, acme) == 1


def test_reply_reopens_resolved_ticket_but_closed_ticket_starts_new_one(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.webchat)
    v = {"email": "a@example.com"}
    _, first = receive(db, ch, {"session_id": "s1", "visitor": v, "text": "hi"})
    first.ticket.status = TicketStatus.resolved
    first.ticket.resolved_at = datetime.now(UTC)
    db.commit()

    _, again = receive(db, ch, {"session_id": "s1", "visitor": v, "text": "still broken"},
                       steps=[IntakeStep()])
    assert again.ticket.id == first.ticket.id
    assert again.ticket.status == TicketStatus.open and again.ticket.resolved_at is None

    again.ticket.status = TicketStatus.closed
    db.commit()
    _, later = receive(db, ch, {"session_id": "s1", "visitor": v, "text": "one more thing"})
    assert later.ticket.id != first.ticket.id and later.is_new_ticket


def test_duplicate_event_adds_no_message(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    first_event, _ = receive(db, ch, mail("<a1@m>", "hi"))
    # Same message id reaching the worker twice under a different event row.
    dup = InboundEvent(tenant_id=acme.id, channel_id=ch.id, dedup_key=first_event.dedup_key + "",
                       payload=first_event.payload)
    db.execute(InboundEvent.__table__.update().where(InboundEvent.id == first_event.id)
               .values(dedup_key="moved"))
    db.add(dup)
    db.commit()
    ctx = process_inbound_event(db, dup.id)
    db.info.pop("tenant_id", None)
    assert ctx.duplicate
    db.refresh(dup)
    assert dup.status == InboundStatus.duplicate
    assert count(db, Message, acme) == 1


def test_processing_twice_is_a_no_op(db, acme):
    ch, _ = make_channel(db, acme, ChannelType.email)
    event, _ = receive(db, ch, mail("<a1@m>", "hi"))
    assert process_inbound_event(db, event.id) is None
    assert process_inbound_event(db, uuid.uuid4()) is None
    assert count(db, Message, acme) == 1


def test_failing_step_rolls_back_and_marks_event_failed(db, acme):
    class Boom:
        name = "boom"

        def run(self, db, ctx):
            raise RuntimeError("model unavailable")

    ch, _ = make_channel(db, acme, ChannelType.email)
    with pytest.raises(RuntimeError):
        receive(db, ch, mail("<a1@m>", "hi"), steps=[IntakeStep(), Boom()])
    db.info.pop("tenant_id", None)

    event = db.scalar(select(InboundEvent))
    assert event.status == InboundStatus.failed and event.attempts == 1
    assert "boom: RuntimeError" in event.error
    assert count(db, Ticket, acme) == 0  # intake's writes were rolled back

    # The retry succeeds once the step works.
    ctx = process_inbound_event(db, event.id)
    assert ctx.ticket is not None
    db.refresh(event)
    assert event.status == InboundStatus.processed and event.attempts == 2


def test_stop_ends_pipeline(db, acme):
    ran = []

    class Stopper:
        name = "stopper"

        def run(self, db, ctx):
            ran.append(self.name)
            return StepResult("stopped", stop=True)

    class Never:
        name = "never"

        def run(self, db, ctx):
            ran.append(self.name)
            return StepResult("ran")

    ch, _ = make_channel(db, acme, ChannelType.email)
    receive(db, ch, mail("<a1@m>", "hi"), steps=[IntakeStep(), Stopper(), Never()])
    assert ran == ["stopper"]


def test_tickets_never_cross_tenants(db, two_tenants):
    (acme, _), (globex, _) = two_tenants
    a_ch, _ = make_channel(db, acme, ChannelType.webchat)
    g_ch, _ = make_channel(db, globex, ChannelType.webchat)
    v = {"email": "same@example.com"}
    _, a = receive(db, a_ch, {"session_id": "s1", "visitor": v, "text": "hi"})
    _, g = receive(db, g_ch, {"session_id": "s1", "visitor": v, "text": "hi"})
    assert a.ticket.tenant_id == acme.id and g.ticket.tenant_id == globex.id
    assert a.customer.id != g.customer.id


def test_requeue_stale_sends_only_old_received_events(db, acme, monkeypatch):
    from app.workers import tasks

    ch, _ = make_channel(db, acme, ChannelType.api)
    old = datetime.now(UTC) - timedelta(minutes=5)
    rows = [
        InboundEvent(tenant_id=acme.id, channel_id=ch.id, dedup_key="old", payload={},
                     created_at=old),
        InboundEvent(tenant_id=acme.id, channel_id=ch.id, dedup_key="new", payload={}),
        InboundEvent(tenant_id=acme.id, channel_id=ch.id, dedup_key="done", payload={},
                     created_at=old, status=InboundStatus.processed),
    ]
    db.add_all(rows)
    db.commit()

    sent = []
    monkeypatch.setattr(tasks, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(tasks.process_inbound, "delay", lambda eid: sent.append(eid))
    assert tasks.requeue_stale() == 1
    assert sent == [str(rows[0].id)]


class _NoClose:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *a):
        return False
