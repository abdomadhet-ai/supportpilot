"""Step 9 (last): send the draft automatically, or leave it for a person.

Auto-send only when ALL hold: not escalated, a draft exists, the model says it is answerable,
confidence >= tenant threshold, the category is on the tenant's auto-send list, no action
waits for approval, and the run allows it (re-generation never auto-sends).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.replies import send_reply
from app.db.enums import ActorType, TicketStatus
from app.db.models import Escalation, SuggestedReply
from app.pipeline.classify import ClassificationOutput
from app.pipeline.context import PipelineContext, StepResult


def blockers(ctx: PipelineContext) -> list[str]:
    s = ctx.settings
    out: ClassificationOutput = ctx.data["classification"]
    draft: SuggestedReply | None = ctx.data.get("draft")
    why = []
    if not ctx.data.get("allow_auto_send", True):
        why.append("manual_regeneration")
    if ctx.data.get("escalated"):
        why.append("escalated")
    if draft is None:
        why.append("no_draft")
    else:
        if not ctx.data.get("draft_answerable", False):
            why.append("not_answerable")
        if draft.confidence < s.auto_send_min_confidence:
            why.append(f"confidence {draft.confidence:.2f} < {s.auto_send_min_confidence}")
    if out.category not in s.auto_send_categories:
        why.append(f"category {out.category.value} not auto-send")
    if ctx.data.get("actions_pending_approval"):
        why.append("actions_pending_approval")
    return why


class RouteStep:
    name = "route"

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        ticket = ctx.ticket
        reasons = blockers(ctx)

        # No usable knowledge-base source: a person must answer (one of the escalation rules).
        grounded_elsewhere = ctx.data.get("tool_results") or ctx.data.get("pending_actions")
        if ctx.data.get("no_sources") and not grounded_elsewhere \
                and not ctx.data.get("escalated"):
            exists = db.scalar(select(Escalation.id).where(
                Escalation.ticket_id == ticket.id, Escalation.resolved_at.is_(None)))
            if not exists:
                out: ClassificationOutput = ctx.data["classification"]
                team = ticket.team or ctx.settings.escalation_team
                esc = Escalation(ticket_id=ticket.id, reason_code="no_kb_sources",
                                 reason_detail="no knowledge-base article matched",
                                 summary=out.summary, team=team)
                db.add(esc)
                db.flush()
                audit.record(db, event="ticket.escalated", entity_type="escalation",
                             entity_id=esc.id, ticket_id=ticket.id,
                             payload={"reasons": {"no_kb_sources": "rule"}, "team": team})
            ticket.status = TicketStatus.escalated
            ctx.data["escalated"] = True
            return StepResult("human_review", details={"blockers": ["no_kb_sources",
                                                                    *reasons]})

        if reasons:
            if ticket.status in (TicketStatus.new,) and not ctx.data.get("pending_actions"):
                ticket.status = TicketStatus.open
            return StepResult("human_review", details={"blockers": reasons})

        draft: SuggestedReply = ctx.data["draft"]
        send_reply(db, ticket, draft.body, actor_type=ActorType.ai, suggestion=draft)
        ctx.data["auto_sent"] = True
        return StepResult("auto_sent", details={"reply_id": str(draft.id),
                                                "confidence": draft.confidence})
