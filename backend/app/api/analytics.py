"""Support metrics for a period. Every query is tenant-scoped by the session.

Definitions (also shown in the dashboard):
- volume: tickets created in the period (by day, category, channel).
- auto_resolve_rate: tickets whose customer got an AI reply and never a human reply.
- first_response: minutes from ticket creation to the first outbound reply (AI or human).
- escalation_rate: tickets with at least one escalation.
- edit_rate: AI drafts sent by an agent with changes, out of all AI drafts sent by agents.
- sla_first_response_met: tickets answered before their first-response due time.
- llm usage: tokens, cost and latency of every LLM step (from the audit log).
- csat: not collected yet (stub).
"""

from datetime import UTC, datetime, timedelta
from statistics import median

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Numeric, and_, cast, exists, func, select
from sqlalchemy.orm import Session

from app.core.deps import supervisor_or_admin
from app.db.enums import ActorType, MessageDirection, ReplyStatus
from app.db.models import AuditLog, Channel, Escalation, Message, SuggestedReply, Ticket, User
from app.db.session import get_db

router = APIRouter(prefix="/analytics", tags=["analytics"])

LLM_STEPS = ("pipeline.classify", "pipeline.actions", "pipeline.draft")


def _fill_days(rows, days: int) -> list[dict]:
    counts = {d.date(): n for d, n in rows}
    today = datetime.now(UTC).date()
    return [{"date": (day := today - timedelta(days=i)).isoformat(), "count": counts.get(day, 0)}
            for i in range(days - 1, -1, -1)]


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


@router.get("")
def overview(days: int = Query(30, ge=1, le=365), _: User = Depends(supervisor_or_admin),
             db: Session = Depends(get_db)) -> dict:
    since = datetime.now(UTC) - timedelta(days=days)
    in_period = Ticket.created_at >= since
    total = db.scalar(select(func.count()).select_from(Ticket).where(in_period)) or 0

    by_day = db.execute(
        select(func.date_trunc("day", Ticket.created_at).label("d"), func.count())
        .where(in_period).group_by("d").order_by("d")).all()
    by_category = db.execute(select(Ticket.category, func.count()).where(in_period)
                             .group_by(Ticket.category)).all()
    by_channel = db.execute(select(Channel.type, func.count()).select_from(Ticket)
                            .join(Channel, Channel.id == Ticket.channel_id)
                            .where(in_period).group_by(Channel.type)).all()
    by_status = db.execute(select(Ticket.status, func.count()).where(in_period)
                           .group_by(Ticket.status)).all()

    def replied_by(actor: ActorType):
        return exists().where(Message.ticket_id == Ticket.id,
                              Message.direction == MessageDirection.outbound,
                              Message.author_type == actor)

    answered = db.scalar(select(func.count()).select_from(Ticket).where(in_period,
                                                    Ticket.first_response_at.is_not(None))) or 0
    auto_resolved = db.scalar(select(func.count()).select_from(Ticket).where(
        in_period, replied_by(ActorType.ai), ~replied_by(ActorType.user))) or 0
    escalated = db.scalar(select(func.count()).select_from(Ticket).where(
        in_period, exists().where(Escalation.ticket_id == Ticket.id))) or 0

    frt = [(r - c).total_seconds() / 60 for c, r in db.execute(
        select(Ticket.created_at, Ticket.first_response_at)
        .where(in_period, Ticket.first_response_at.is_not(None)))]
    with_sla = db.execute(select(Ticket.first_response_at, Ticket.sla_first_response_due_at)
                          .where(in_period, Ticket.sla_first_response_due_at.is_not(None),
                                 Ticket.first_response_at.is_not(None))).all()
    sla_met = sum(1 for r, due in with_sla if r <= due)

    sent_by_agent = and_(SuggestedReply.status == ReplyStatus.sent,
                         SuggestedReply.created_at >= since,
                         exists().where(Message.ticket_id == SuggestedReply.ticket_id,
                                        Message.author_type == ActorType.user,
                                        Message.direction == MessageDirection.outbound))
    agent_sent = db.scalar(select(func.count()).select_from(SuggestedReply)
                           .where(sent_by_agent)) or 0
    edited = db.scalar(select(func.count()).select_from(SuggestedReply).where(
        sent_by_agent, SuggestedReply.edited_by_user_id.is_not(None))) or 0

    p = AuditLog.payload
    usage = db.execute(
        select(AuditLog.event, func.count(),
               func.coalesce(func.sum(cast(p["tokens"].astext, Numeric)), 0),
               func.coalesce(func.sum(cast(p["cost_usd"].astext, Numeric)), 0),
               func.avg(cast(p["latency_ms"].astext, Numeric)))
        .where(AuditLog.event.in_(LLM_STEPS), AuditLog.created_at >= since,
               p.has_key("tokens"))
        .group_by(AuditLog.event)).all()
    steps = {e.removeprefix("pipeline."): {"calls": n, "tokens": int(tok), "cost_usd": float(c),
                                           "avg_latency_ms": round(float(lat or 0))}
             for e, n, tok, c, lat in usage}
    total_cost = sum(s["cost_usd"] for s in steps.values())
    analysed = db.scalar(select(func.count(func.distinct(AuditLog.ticket_id))).where(
        AuditLog.event == "pipeline.classify", AuditLog.created_at >= since)) or 0

    return {
        "days": days,
        "tickets": total,
        "volume_by_day": _fill_days(by_day, days),
        "by_category": {(c.value if c else "unclassified"): n for c, n in by_category},
        "by_channel": {c.value: n for c, n in by_channel},
        "by_status": {s.value: n for s, n in by_status},
        "auto_resolve_rate": _rate(auto_resolved, answered),
        "auto_resolved": auto_resolved,
        "escalation_rate": _rate(escalated, total),
        "escalated": escalated,
        "first_response_minutes": {
            "median": round(median(frt), 1) if frt else None,
            "average": round(sum(frt) / len(frt), 1) if frt else None,
            "answered": len(frt),
        },
        "sla_first_response_met_rate": _rate(sla_met, len(with_sla)),
        "edit_rate": _rate(edited, agent_sent),
        "drafts_sent_by_agents": agent_sent,
        "llm": {
            "steps": steps,
            "total_cost_usd": round(total_cost, 6),
            "cost_per_ticket_usd": round(total_cost / analysed, 6) if analysed else None,
        },
        "csat": {"score": None, "responses": 0, "note": "not collected yet"},
    }
