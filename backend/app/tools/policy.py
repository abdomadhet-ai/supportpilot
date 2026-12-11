"""Policy engine: decides auto / approval / forbidden for every proposed tool call,
whatever the model asked for. Checks run in order; the strictest result wins.

Tenant policy (action_policies row):
    mode: auto | approval | forbidden
    limits (all optional):
        forbidden_above: amount above which the call is refused
        max_auto_amount: amount above which an 'auto' call needs approval
        requires_identity_check: auto only when the sender's identity is verified
        requires_customer_confirmation: auto only when the customer confirmed (close_ticket)
        approver_roles: roles allowed to approve (default: any staff)
"""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.db.enums import PolicyMode, Role, TicketStatus
from app.db.models import ActionPolicy
from app.tools.adapters.base import AdapterError
from app.tools.registry import TOOLS, Tool, ToolContext

ORDER = [PolicyMode.auto, PolicyMode.approval, PolicyMode.forbidden]


@dataclass
class Decision:
    mode: PolicyMode
    reason: str
    args: BaseModel | None = None
    approver_roles: tuple[Role, ...] = (Role.admin, Role.supervisor, Role.agent)


def _stricter(a: PolicyMode, b: PolicyMode) -> PolicyMode:
    return a if ORDER.index(a) >= ORDER.index(b) else b


def decide(tool_name: str, raw_args: dict[str, Any], ctx: ToolContext,
           policy: ActionPolicy | None) -> Decision:
    tool: Tool | None = TOOLS.get(tool_name)
    if tool is None:
        return Decision(PolicyMode.forbidden, f"unknown tool '{tool_name}'")
    try:
        args = tool.args.model_validate(raw_args)
    except ValidationError as e:
        return Decision(PolicyMode.forbidden, f"invalid arguments: {e.error_count()} error(s)")

    # Ownership: a tool may only touch this ticket's customer and their orders.
    if tool.customer_arg and getattr(args, tool.customer_arg) != ctx.customer.external_id:
        return Decision(PolicyMode.forbidden, "customer is not this ticket's customer", args)
    if tool.order_arg:
        try:
            order = ctx.adapters.orders.get_order(getattr(args, tool.order_arg))
        except AdapterError:
            return Decision(PolicyMode.forbidden, "order not found", args)
        if order.get("customer_external_id") != ctx.customer.external_id:
            return Decision(PolicyMode.forbidden, "order belongs to another customer", args)
        ctx.extra["order"] = order
    if tool.name == "close_ticket" and args.ticket_id not in (None, str(ctx.ticket.id)):
        return Decision(PolicyMode.forbidden, "can only close the current ticket", args)

    limits = policy.limits if policy else {}
    mode = policy.mode if policy else tool.default_mode
    reasons = [f"policy: {mode.value}"]
    roles = tuple(Role(r) for r in limits.get("approver_roles", [])) or \
        (Role.admin, Role.supervisor, Role.agent)

    if tool.amount_arg:
        amount = getattr(args, tool.amount_arg)
        order = ctx.extra.get("order") or {}
        if order and amount + order.get("refunded", 0) > order.get("total", 0):
            return Decision(PolicyMode.forbidden, "amount exceeds the order total", args)
        if "forbidden_above" in limits and amount > limits["forbidden_above"]:
            return Decision(PolicyMode.forbidden,
                            f"amount {amount} above limit {limits['forbidden_above']}", args)
        if "max_auto_amount" in limits and amount > limits["max_auto_amount"]:
            mode = _stricter(mode, PolicyMode.approval)
            reasons.append(f"amount above auto limit {limits['max_auto_amount']}")
    if limits.get("requires_identity_check") and not ctx.identity_verified:
        mode = _stricter(mode, PolicyMode.approval)
        reasons.append("sender identity not verified")
    if limits.get("requires_customer_confirmation") and not getattr(
            args, "customer_confirmed", False):
        mode = _stricter(mode, PolicyMode.approval)
        reasons.append("customer has not confirmed")
    # On an escalated ticket a person decides everything that changes state.
    if not tool.read_only and ctx.ticket.status == TicketStatus.escalated:
        mode = _stricter(mode, PolicyMode.approval)
        reasons.append("ticket is escalated")
    return Decision(mode, "; ".join(reasons), args, roles)
