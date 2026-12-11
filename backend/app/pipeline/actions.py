"""Step 8: the model proposes tool calls; the policy engine decides; allowed ones run.

Runs before retrieval and drafting so that results (e.g. an order's status) can be used
in the reply, and pending approvals are mentioned instead of promised.
"""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActionStatus, ActorType, MessageDirection
from app.db.models import Action, Message
from app.llm.base import LLMProvider, LLMRefused
from app.llm.factory import get_llm
from app.llm.prompts import ACTIONS_SYSTEM, actions_user_prompt
from app.pipeline.context import PipelineContext, StepResult
from app.pipeline.draft import restore_placeholders
from app.tools import executor
from app.tools.registry import TOOLS

MAX_CALLS = 3
# No automation at all for these: a person handles the whole conversation.
NO_AUTOMATION_REASONS = {"safety_risk", "violence_threat"}


class LookupOrder(BaseModel):
    tool: Literal["lookup_order_status"]
    order_id: str


class LookupAccount(BaseModel):
    tool: Literal["lookup_customer_account"]
    customer_id: str


class ResendInvoice(BaseModel):
    tool: Literal["resend_invoice"]
    order_id: str


class ResetPassword(BaseModel):
    tool: Literal["reset_password_link"]
    customer_id: str


class UpdateAddress(BaseModel):
    tool: Literal["update_shipping_address"]
    order_id: str
    address: str


class Refund(BaseModel):
    tool: Literal["issue_refund"]
    order_id: str
    amount: float


class CancelSubscription(BaseModel):
    tool: Literal["cancel_subscription"]
    customer_id: str


class CloseTicket(BaseModel):
    tool: Literal["close_ticket"]
    customer_confirmed: bool


# Plain union (anyOf), which OpenAI strict mode accepts; the Literal field picks the type.
ProposedCall = (LookupOrder | LookupAccount | ResendInvoice | ResetPassword | UpdateAddress
                | Refund | CancelSubscription | CloseTicket)


class ActionsOutput(BaseModel):
    calls: list[ProposedCall]
    reason: str


class ActionsStep:
    name = "actions"

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self._llm = llm

    @property
    def llm(self) -> LLMProvider:
        return self._llm or get_llm()

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        reasons = ctx.data.get("escalation_reasons", {})
        if NO_AUTOMATION_REASONS & reasons.keys():
            return StepResult("skipped_sensitive")

        history = db.scalars(
            select(Message).where(Message.ticket_id == ctx.ticket.id,
                                  Message.direction != MessageDirection.internal_note)
            .order_by(Message.created_at.desc()).limit(6)
        ).all()
        convo = [("customer" if m.direction == MessageDirection.inbound else "support",
                  m.body_redacted or "[not available]") for m in reversed(history)]
        customer = {"customer_id": ctx.customer.external_id, "tier": ctx.customer.tier.value}
        try:
            res = self.llm.structured(system=ACTIONS_SYSTEM,
                                      user=actions_user_prompt(convo, customer),
                                      schema=ActionsOutput, name="actions")
        except LLMRefused:
            return StepResult("refused")

        mapping = ctx.data.get("pii_mapping", {})
        results, pending, summary = [], [], []
        for call in res.value.calls[:MAX_CALLS]:
            args = call.model_dump(exclude={"tool"})
            args = {k: restore_placeholders(v, mapping) if isinstance(v, str) else v
                    for k, v in args.items()}
            action = None
            if not TOOLS[call.tool].read_only:
                # Re-analysis must not file the same refund/address change twice.
                action = db.scalar(select(Action).where(
                    Action.ticket_id == ctx.ticket.id, Action.tool == call.tool,
                    Action.inputs == args,
                    Action.status.in_([ActionStatus.pending_approval, ActionStatus.executed,
                                       ActionStatus.approved])))
            if action is None:
                action = executor.propose(db, ctx.ticket, call.tool, args,
                                          requested_by=ActorType.ai)
            summary.append({"tool": call.tool, "status": action.status.value,
                            "reason": action.policy_reason})
            if action.status == ActionStatus.executed:
                results.append(action)
            elif action.status == ActionStatus.pending_approval:
                pending.append(action)

        ctx.data["tool_results"] = results
        ctx.data["pending_actions"] = pending
        ctx.data["actions_pending_approval"] = bool(pending)
        u = res.usage
        return StepResult("proposed" if summary else "none", details={
            "actions": summary, "reason": res.value.reason,
            "tokens": u.prompt_tokens + u.completion_tokens, "cost_usd": str(u.cost_usd),
            "latency_ms": u.latency_ms,
        })
