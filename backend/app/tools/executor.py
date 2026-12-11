"""The only path from a proposed action to an adapter call. Everything is audited."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.db.enums import ActionStatus, ActorType, ChannelType, PolicyMode, TicketStatus
from app.db.models import Action, ActionPolicy, Ticket, User
from app.tools import policy
from app.tools.adapters import get_adapters
from app.tools.adapters.base import AdapterError
from app.tools.registry import TOOLS, ToolContext


class ActionNotAllowed(RuntimeError):
    pass


def tool_context(ticket: Ticket, *, identity_verified: bool | None = None) -> ToolContext:
    if identity_verified is None:
        # Email from the address on file counts as verified; chat/API identities are claims.
        identity_verified = ticket.channel.type == ChannelType.email
    return ToolContext(ticket=ticket, customer=ticket.customer, adapters=get_adapters(),
                       identity_verified=identity_verified)


def _policy_row(db: Session, tool: str) -> ActionPolicy | None:
    return db.scalar(select(ActionPolicy).where(ActionPolicy.tool == tool))


def _execute(db: Session, action: Action, ctx: ToolContext, args: Any) -> Action:
    tool = TOOLS[action.tool]
    try:
        action.outputs = tool.run(ctx, args)
        action.status = ActionStatus.executed
        action.executed_at = datetime.now(UTC)
        if tool.name == "close_ticket":
            ctx.ticket.status = TicketStatus.closed
            ctx.ticket.resolved_at = ctx.ticket.resolved_at or action.executed_at
    except AdapterError as e:
        action.status, action.error = ActionStatus.failed, str(e)[:1000]
    audit.record(db, event=f"action.{action.status.value}", entity_type="action",
                 entity_id=action.id, ticket_id=action.ticket_id,
                 actor_type=ActorType.system,
                 payload={"tool": action.tool, "outputs": action.outputs, "error": action.error})
    return action


def propose(db: Session, ticket: Ticket, tool_name: str, args: dict[str, Any], *,
            requested_by: ActorType, user: User | None = None,
            ctx: ToolContext | None = None) -> Action:
    """Record a proposed call, decide its policy, and run it now if allowed."""
    ctx = ctx or tool_context(ticket)
    decision = policy.decide(tool_name, args, ctx, _policy_row(db, tool_name))
    action = Action(
        ticket_id=ticket.id, tool=tool_name, inputs=args, policy_decision=decision.mode,
        policy_reason=decision.reason, requested_by_type=requested_by,
        requested_by_user_id=user.id if user else None,
        status={PolicyMode.auto: ActionStatus.approved,
                PolicyMode.approval: ActionStatus.pending_approval,
                PolicyMode.forbidden: ActionStatus.forbidden}[decision.mode],
    )
    db.add(action)
    db.flush()
    audit.record(db, event="action.proposed", entity_type="action", entity_id=action.id,
                 ticket_id=ticket.id, actor_type=requested_by,
                 actor_user_id=user.id if user else None,
                 payload={"tool": tool_name, "inputs": args, "decision": decision.mode.value,
                          "reason": decision.reason})
    if decision.mode == PolicyMode.auto:
        _execute(db, action, ctx, decision.args)
    elif decision.mode == PolicyMode.approval and ticket.status not in (
            TicketStatus.escalated, TicketStatus.closed):
        ticket.status = TicketStatus.pending_approval
    db.flush()
    return action


def _settle_ticket(db: Session, ticket: Ticket) -> None:
    """Leave pending_approval once nothing waits for approval any more."""
    waiting = db.scalar(select(Action.id).where(
        Action.ticket_id == ticket.id, Action.status == ActionStatus.pending_approval))
    if not waiting and ticket.status == TicketStatus.pending_approval:
        ticket.status = TicketStatus.open


def approve(db: Session, action: Action, user: User) -> Action:
    if action.status != ActionStatus.pending_approval:
        raise ActionNotAllowed(f"action is {action.status.value}")
    ticket = db.get(Ticket, action.ticket_id)
    ctx = tool_context(ticket, identity_verified=True)  # a person checked the request
    # Policy is checked again: limits may have changed since the proposal.
    decision = policy.decide(action.tool, action.inputs, ctx, _policy_row(db, action.tool))
    if decision.mode == PolicyMode.forbidden:
        action.status, action.policy_reason = ActionStatus.forbidden, decision.reason
        audit.record(db, event="action.forbidden", entity_type="action", entity_id=action.id,
                     ticket_id=action.ticket_id, actor_type=ActorType.user,
                     actor_user_id=user.id, payload={"reason": decision.reason})
        _settle_ticket(db, ticket)
        raise ActionNotAllowed(decision.reason)
    if user.role not in decision.approver_roles:
        raise ActionNotAllowed(f"role '{user.role.value}' cannot approve {action.tool}")
    action.status, action.approved_by_user_id = ActionStatus.approved, user.id
    audit.record(db, event="action.approved", entity_type="action", entity_id=action.id,
                 ticket_id=action.ticket_id, actor_type=ActorType.user, actor_user_id=user.id)
    _execute(db, action, ctx, decision.args)
    _settle_ticket(db, ticket)
    return action


def reject(db: Session, action: Action, user: User, reason: str | None = None) -> Action:
    if action.status != ActionStatus.pending_approval:
        raise ActionNotAllowed(f"action is {action.status.value}")
    action.status, action.approved_by_user_id = ActionStatus.rejected, user.id
    action.error = reason
    audit.record(db, event="action.rejected", entity_type="action", entity_id=action.id,
                 ticket_id=action.ticket_id, actor_type=ActorType.user, actor_user_id=user.id,
                 payload={"reason": reason})
    _settle_ticket(db, db.get(Ticket, action.ticket_id))
    return action


def human_request(db: Session, ticket: Ticket, tool_name: str, args: dict, user: User) -> Action:
    """An agent runs a tool from the dashboard. Approval-level tools are approved by the
    requester when their role may approve; forbidden stays forbidden."""
    action = propose(db, ticket, tool_name, args, requested_by=ActorType.user, user=user,
                     ctx=tool_context(ticket, identity_verified=True))
    if action.status == ActionStatus.pending_approval:
        try:
            approve(db, action, user)
        except ActionNotAllowed:
            pass  # stays pending for someone with the right role
    return action
