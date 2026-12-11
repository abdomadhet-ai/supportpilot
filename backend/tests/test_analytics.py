"""Phase 8: analytics numbers on a small, fully known data set."""

from datetime import UTC, datetime, timedelta

from app.db.enums import (
    ActorType,
    Category,
    ChannelType,
    MessageDirection,
    ReplyStatus,
    TicketStatus,
)
from app.db.models import AuditLog, Customer, Escalation, Message, SuggestedReply, Ticket
from app.db.tenancy import set_tenant
from tests.conftest import auth_headers, make_channel


def test_analytics_overview(client, db, two_tenants):
    (acme, users), (globex, _) = two_tenants
    chat, _ = make_channel(db, acme, ChannelType.webchat)
    email, _ = make_channel(db, acme, ChannelType.email)
    set_tenant(db, acme.id)
    cust = Customer(external_id="C-1", name="C", email="c@example.com")
    db.add(cust)
    db.flush()
    now = datetime.now(UTC)
    agent = next(iter(users.values()))

    def ticket(channel, category, minutes_to_reply, by, escalate=False, sla_minutes=60):
        created = now - timedelta(hours=2)
        t = Ticket(customer_id=cust.id, channel_id=channel.id, category=category,
                   status=TicketStatus.open, created_at=created,
                   sla_first_response_due_at=created + timedelta(minutes=sla_minutes))
        db.add(t)
        db.flush()
        db.add(Message(ticket_id=t.id, direction=MessageDirection.inbound,
                       author_type=ActorType.customer, body="q"))
        if minutes_to_reply is not None:
            t.first_response_at = created + timedelta(minutes=minutes_to_reply)
            db.add(Message(ticket_id=t.id, direction=MessageDirection.outbound, author_type=by,
                           author_user_id=agent.id if by == ActorType.user else None,
                           body="a"))
        if escalate:
            db.add(Escalation(ticket_id=t.id, reason_code="manual"))
        db.add(AuditLog(ticket_id=t.id, entity_type="message", event="pipeline.classify",
                        actor_type=ActorType.system,
                        payload={"tokens": 1000, "cost_usd": "0.0002", "latency_ms": 1500}))
        db.flush()
        return t

    ticket(chat, Category.shipping, 1, ActorType.ai)                 # auto-resolved, SLA met
    t2 = ticket(chat, Category.refund, 30, ActorType.user)           # human, SLA met
    ticket(email, Category.refund, 90, ActorType.user, escalate=True)  # SLA missed
    ticket(email, Category.general, None, None, escalate=True)        # not answered yet
    for edited in (True, False):
        db.add(SuggestedReply(ticket_id=t2.id, body="d", confidence=0.7, model="m",
                              status=ReplyStatus.sent,
                              edited_by_user_id=agent.id if edited else None))
    db.commit()
    db.info.pop("tenant_id")

    agent_h = auth_headers(client, "acme", "agent@acme.test")
    assert client.get("/api/v1/analytics", headers=agent_h).status_code == 403
    r = client.get("/api/v1/analytics", headers=auth_headers(client, "acme", "admin@acme.test"))
    a = r.json()
    assert a["tickets"] == 4
    assert a["by_category"] == {"shipping": 1, "refund": 2, "general": 1}
    assert a["by_channel"] == {"webchat": 2, "email": 2}
    assert a["auto_resolved"] == 1 and a["auto_resolve_rate"] == round(1 / 3, 4)
    assert a["escalation_rate"] == 0.5
    assert a["first_response_minutes"] == {"median": 30.0, "average": round(121 / 3, 1),
                                           "answered": 3}
    assert a["sla_first_response_met_rate"] == round(2 / 3, 4)
    assert a["edit_rate"] == 0.5
    assert a["llm"]["steps"]["classify"] == {"calls": 4, "tokens": 4000, "cost_usd": 0.0008,
                                             "avg_latency_ms": 1500}
    assert a["llm"]["cost_per_ticket_usd"] == 0.0002
    assert a["csat"]["score"] is None

    # Another tenant sees none of it.
    g = client.get("/api/v1/analytics",
                   headers=auth_headers(client, "globex", "admin@globex.test")).json()
    assert g["tickets"] == 0 and g["llm"]["steps"] == {}

    detail = client.get(f"/api/v1/tickets/{t2.id}", headers=agent_h).json()
    assert detail["usage"] == {"llm_calls": 1, "tokens": 1000, "cost_usd": 0.0002,
                               "llm_latency_ms": 1500}
