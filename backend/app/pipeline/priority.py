"""Step 5: final priority (model suggestion + fixed rules), team, and SLA due times."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import CustomerTier, Priority, Sentiment
from app.db.models import SLAPolicy
from app.pipeline.classify import ClassificationOutput
from app.pipeline.context import PipelineContext, StepResult

LEVELS = [Priority.low, Priority.medium, Priority.high, Priority.urgent]
URGENT_REASONS = {"safety_risk", "violence_threat", "legal_threat",
                  "fraud_or_account_takeover", "security_breach"}


def _bump(p: Priority, steps: int = 1) -> Priority:
    return LEVELS[min(LEVELS.index(p) + steps, len(LEVELS) - 1)]


def decide_priority(out: ClassificationOutput, tier: CustomerTier,
                    reasons: dict[str, str]) -> tuple[Priority, list[str]]:
    priority = out.suggested_priority
    why = [f"model: {priority.value} ({out.priority_reason})"]

    urgent = sorted(URGENT_REASONS & reasons.keys())
    if urgent:
        priority = Priority.urgent
        why.append("urgent: " + ", ".join(urgent))
    if tier == CustomerTier.vip and priority != Priority.urgent:
        priority = _bump(priority)
        why.append("+1 VIP customer")
    if out.sentiment == Sentiment.very_negative and priority != Priority.urgent:
        priority = _bump(priority)
        why.append("+1 very negative sentiment")
    if "repeat_contact" in reasons and priority != Priority.urgent:
        priority = _bump(priority)
        why.append("+1 repeat contact")
    return priority, why


class PriorityStep:
    name = "priority"

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        out: ClassificationOutput = ctx.data["classification"]
        reasons = ctx.data.get("escalation_reasons", {})
        tier = ctx.customer.tier
        priority, why = decide_priority(out, tier, reasons)
        reason_text = "; ".join(why)

        ticket = ctx.ticket
        ticket.priority = priority
        ticket.priority_reason = reason_text
        row = ctx.data["classification_row"]
        row.priority, row.priority_reason = priority, reason_text
        if not ctx.data.get("escalated"):
            ticket.team = ctx.settings.category_teams.get(out.category.value, "general")

        sla = db.scalar(select(SLAPolicy).where(SLAPolicy.customer_tier == tier,
                                                SLAPolicy.priority == priority))
        if sla:
            # Measured from ticket creation; a priority change moves the deadlines.
            if ticket.first_response_at is None:
                ticket.sla_first_response_due_at = (
                    ticket.created_at + timedelta(minutes=sla.first_response_minutes))
            ticket.sla_resolution_due_at = (
                ticket.created_at + timedelta(minutes=sla.resolution_minutes))
        db.flush()
        ctx.data["priority"] = priority
        return StepResult(priority.value, details={
            "priority": priority.value, "why": why, "team": ticket.team,
            "sla_first_response_due_at": ticket.sla_first_response_due_at.isoformat()
            if ticket.sla_first_response_due_at else None,
        })
