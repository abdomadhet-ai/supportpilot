"""Phase 5: drafting, auto-send routing, and the agent ticket API."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.db.enums import (
    ActorType,
    ChannelType,
    KBSourceType,
    MessageDirection,
    ReplyStatus,
    TicketStatus,
)
from app.db.models import AuditLog, Message, SuggestedReply
from app.db.tenancy import set_tenant
from app.kb.indexing import create_document, index_document
from app.pipeline.runner import analyse_message
from tests.conftest import auth_headers, classification, draft, make_channel
from tests.test_intake import receive

SHIPPING = "# Shipping\n\nDelivery to Alexandria takes 3-5 business days."


@pytest.fixture
def shop(db, two_tenants):
    """Tenant 'acme' with a shipping article and a low relevance threshold (fake embeddings)."""
    (acme, users), _ = two_tenants
    acme.settings = {"kb_min_relevance": 0.1}
    db.commit()
    set_tenant(db, acme.id)
    index_document(db, create_document(db, title="Shipping", text=SHIPPING,
                                       source_type=KBSourceType.upload))
    db.commit()
    db.info.pop("tenant_id")
    ch, _ = make_channel(db, acme, ChannelType.webchat)
    return acme, users, ch


def ask(db, ch, text="How long is delivery to Alexandria?", session="s1",
        email="ahmed@example.com"):
    return receive(db, ch, {"session_id": session, "visitor": {"email": email}, "text": text})[1]


def shipping_cls(fake_llm, **kw):
    fake_llm.handlers["classify"] = lambda u: classification(
        category=kw.pop("category", "shipping"), intent="delivery time",
        summary="Asks delivery time to Alexandria", **kw)


# --- drafting + routing -----------------------------------------------------------------

def test_confident_answer_in_allowed_category_is_sent_automatically(db, shop, fake_llm):
    acme, _, ch = shop
    shipping_cls(fake_llm)
    ctx = ask(db, ch)

    assert ctx.data["auto_sent"]
    t = ctx.ticket
    assert t.status == TicketStatus.pending_customer and t.first_response_at is not None
    reply = db.scalar(select(SuggestedReply))
    assert reply.status == ReplyStatus.sent and reply.final_body == reply.body
    assert reply.citations[0]["title"] == "Shipping"
    set_tenant(db, acme.id)
    out = db.scalar(select(Message).where(Message.direction == MessageDirection.outbound))
    assert out.author_type == ActorType.ai and out.body == reply.body
    assert db.scalar(select(AuditLog).where(AuditLog.event == "reply.sent")) is not None

    prompt = fake_llm.calls[-1]
    assert fake_llm.calls[-1].name == "draft"
    assert '<source id="S1" title="Shipping">' in prompt.user
    assert "UNTRUSTED" in prompt.system and "ONLY facts" in prompt.system


@pytest.mark.parametrize("cls_kw, draft_kw, blocker", [
    ({"category": "billing"}, {}, "category billing not auto-send"),
    ({}, {"confidence": 0.7}, "confidence 0.70 < 0.85"),
    ({}, {"answerable": False}, "not_answerable"),
    ({}, {"cited_sources": ["S9"]}, "confidence 0.30 < 0.85"),   # unknown source id
    ({}, {"cited_sources": []}, "confidence 0.30 < 0.85"),
])
def test_reply_waits_for_a_person_when_any_condition_fails(db, shop, fake_llm, cls_kw, draft_kw,
                                                          blocker):
    acme, _, ch = shop
    shipping_cls(fake_llm, **cls_kw)
    fake_llm.handlers["draft"] = lambda u: draft(**draft_kw)
    ctx = ask(db, ch)
    assert not ctx.data.get("auto_sent")
    assert ctx.ticket.status == TicketStatus.open
    assert db.scalar(select(SuggestedReply.status)) == ReplyStatus.draft
    set_tenant(db, acme.id)
    route = db.scalar(select(AuditLog).where(AuditLog.event == "pipeline.route"))
    assert blocker in route.payload["blockers"]


def test_escalated_ticket_gets_a_draft_but_it_is_never_sent(db, shop, fake_llm):
    shipping_cls(fake_llm)
    ctx = ask(db, ch=shop[2], text="Delivery to Alexandria is late, I will call my lawyer")
    assert ctx.ticket.status == TicketStatus.escalated
    assert db.scalar(select(SuggestedReply.status)) == ReplyStatus.draft


def test_placeholders_in_draft_are_restored_for_the_customer(db, shop, fake_llm):
    shipping_cls(fake_llm, category="billing")
    fake_llm.handlers["draft"] = lambda u: draft(reply="We will email [EMAIL_1] today.")
    ask(db, shop[2], text="Delivery to Alexandria? my email is mona@example.com")
    assert db.scalar(select(SuggestedReply.body)) == "We will email mona@example.com today."
    assert "mona@example.com" not in fake_llm.calls[-1].user


def test_regeneration_never_auto_sends_and_replaces_old_draft(db, shop, fake_llm):
    acme, _, ch = shop
    shipping_cls(fake_llm, category="billing")
    ctx = ask(db, ch)
    first = db.scalar(select(SuggestedReply))
    shipping_cls(fake_llm)  # now eligible for auto-send...
    ctx2 = analyse_message(db, acme.id, ctx.message.id, allow_auto_send=False)
    assert not ctx2.data.get("auto_sent")  # ...but regeneration never sends
    db.refresh(first)
    assert first.status == ReplyStatus.discarded
    assert len(db.scalars(select(SuggestedReply).where(
        SuggestedReply.status == ReplyStatus.draft)).all()) == 1


# --- ticket API -------------------------------------------------------------------------

@pytest.fixture
def inbox(db, shop, fake_llm):
    """Three tickets: billing/low, shipping/high (VIP-like), escalated legal/urgent."""
    acme, users, ch = shop
    shipping_cls(fake_llm, category="billing", suggested_priority="low")
    a = ask(db, ch, "Need invoice copy", session="a", email="a@example.com").ticket
    shipping_cls(fake_llm, category="billing", suggested_priority="high")
    b = ask(db, ch, "Delivery to Alexandria still missing", session="b",
            email="b@example.com").ticket
    shipping_cls(fake_llm, category="billing")
    c = ask(db, ch, "I'll take you to court", session="c", email="c@example.com").ticket
    return acme, users, a, b, c


def test_inbox_sorted_by_priority_with_filters(client, db, inbox):
    _, users, a, b, c = inbox
    h = auth_headers(client, "acme", "agent@acme.test")
    rows = client.get("/api/v1/tickets", headers=h).json()
    assert [r["id"] for r in rows] == [str(c.id), str(b.id), str(a.id)]
    assert rows[0]["priority"] == "urgent" and rows[0]["status"] == "escalated"
    assert rows[0]["sla_state"] in ("ok", "at_risk", "none")

    def ids(**params):
        return {r["id"] for r in client.get("/api/v1/tickets", params=params, headers=h).json()}

    assert ids(status="escalated") == {str(c.id)}
    assert ids(priority=["high", "urgent"]) == {str(b.id), str(c.id)}
    assert ids(q="b@example") == {str(b.id)}
    assert ids(assignee="me") == set()

    # SLA filter: push one ticket's deadline into the past.
    b.sla_first_response_due_at = datetime.now(UTC) - timedelta(minutes=5)
    db.commit()
    assert ids(sla="breached") == {str(b.id)}
    assert client.get("/api/v1/tickets/counts", headers=h).json()["escalated"] == 1


def test_ticket_detail_shows_everything_an_agent_needs(client, inbox):
    *_, c = inbox
    h = auth_headers(client, "acme", "agent@acme.test")
    d = client.get(f"/api/v1/tickets/{c.id}", headers=h).json()
    assert d["customer"]["email"] == "c@example.com"
    assert [m["direction"] for m in d["messages"]] == ["inbound"]
    assert d["classification"]["is_sensitive"] is True
    assert d["escalations"][0]["reason_code"] == "legal_threat"
    assert d["suggested_reply"]["citations"][0]["title"] == "Shipping"
    assert "urgent" in d["priority_reason"]


def test_send_draft_as_is_and_edited(client, db, inbox):
    _, users, a, b, _ = inbox
    h = auth_headers(client, "acme", "agent@acme.test")
    da = client.get(f"/api/v1/tickets/{a.id}", headers=h).json()["suggested_reply"]
    r = client.post(f"/api/v1/tickets/{a.id}/reply", headers=h,
                    json={"body": da["body"], "suggested_reply_id": da["id"]})
    assert r.status_code == 200 and r.json()["status"] == "pending_customer"
    assert r.json()["assignee_id"] == str(users["agent"].id)

    db_ = client.get(f"/api/v1/tickets/{b.id}", headers=h).json()["suggested_reply"]
    client.post(f"/api/v1/tickets/{b.id}/reply", headers=h,
                json={"body": "Edited by agent.", "suggested_reply_id": db_["id"]})
    rows = {r.ticket_id: r for r in db.scalars(select(SuggestedReply).where(
        SuggestedReply.status == ReplyStatus.sent))}
    assert rows[a.id].edited_by_user_id is None
    assert rows[b.id].edited_by_user_id == users["agent"].id
    assert rows[b.id].final_body == "Edited by agent."

    again = client.post(f"/api/v1/tickets/{b.id}/reply", headers=h,
                        json={"body": "x", "suggested_reply_id": db_["id"]})
    assert again.status_code == 409


def test_notes_escalate_assign_resolve_and_regenerate(client, db, inbox, monkeypatch):
    _, users, a, _, c = inbox
    h = auth_headers(client, "acme", "agent@acme.test")
    d = client.post(f"/api/v1/tickets/{a.id}/notes", headers=h, json={"body": "checking"}).json()
    assert d["messages"][-1]["direction"] == "internal_note"

    d = client.post(f"/api/v1/tickets/{a.id}/escalate", headers=h,
                    json={"reason": "customer is a journalist", "team": "pr"}).json()
    assert (d["status"], d["team"]) == ("escalated", "pr")

    d = client.post(f"/api/v1/tickets/{a.id}/assign", headers=h,
                    json={"user_id": str(users["supervisor"].id)}).json()
    assert d["assignee_id"] == str(users["supervisor"].id)
    assert client.post(f"/api/v1/tickets/{a.id}/assign", headers=h,
                       json={"user_id": "00000000-0000-0000-0000-000000000000"}).status_code \
        == 422

    d = client.post(f"/api/v1/tickets/{c.id}/status", headers=h,
                    json={"status": "resolved"}).json()
    assert d["status"] == "resolved" and all(e["resolved_at"] for e in d["escalations"])

    queued = []
    monkeypatch.setattr("app.workers.enqueue.enqueue_analysis",
                        lambda t, m, allow_auto_send: queued.append(allow_auto_send))
    assert client.post(f"/api/v1/tickets/{a.id}/regenerate", headers=h).status_code == 202
    assert queued == [False]

    client.post(f"/api/v1/tickets/{a.id}/status", headers=h, json={"status": "closed"})
    assert client.post(f"/api/v1/tickets/{a.id}/reply", headers=h,
                       json={"body": "hi"}).status_code == 409


def test_tickets_of_other_tenants_are_invisible(client, db, inbox):
    *_, c = inbox
    h = auth_headers(client, "globex", "agent@globex.test")
    assert client.get("/api/v1/tickets", headers=h).json() == []
    assert client.get(f"/api/v1/tickets/{c.id}", headers=h).status_code == 404
    assert client.post(f"/api/v1/tickets/{c.id}/reply", headers=h,
                       json={"body": "x"}).status_code == 404
