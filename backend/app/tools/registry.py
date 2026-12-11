"""The actions the system can take, as tools with typed inputs.

The LLM only *proposes* tool calls. Every call goes through app.tools.executor, which asks the
policy engine first and is the only code that calls an adapter.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from app.db.enums import PolicyMode
from app.db.models import Customer, Ticket
from app.tools.adapters import Adapters


class OrderArgs(BaseModel):
    order_id: str = Field(min_length=1, max_length=64)


class CustomerArgs(BaseModel):
    customer_id: str = Field(min_length=1, max_length=128, description="customer external id")


class AddressArgs(OrderArgs):
    address: str = Field(min_length=5, max_length=500)


class RefundArgs(OrderArgs):
    amount: float = Field(gt=0, le=1_000_000)


class CloseArgs(BaseModel):
    ticket_id: str | None = Field(default=None, max_length=64)
    customer_confirmed: bool = False


@dataclass
class ToolContext:
    ticket: Ticket
    customer: Customer
    adapters: Adapters
    # True when the channel proves the sender owns the account (e.g. email from the address
    # on file). Web chat / API identities are claims, so they are not verified.
    identity_verified: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    run: Callable[[ToolContext, Any], dict]
    default_mode: PolicyMode
    read_only: bool = False
    # Which args identify an order / customer: the policy checks they belong to this customer.
    order_arg: str | None = None
    customer_arg: str | None = None
    # Money moved, for amount limits.
    amount_arg: str | None = None


def _order(ctx: ToolContext, a: OrderArgs) -> dict:
    o = ctx.adapters.orders.get_order(a.order_id)
    return {k: o[k] for k in ("order_id", "status", "carrier", "tracking", "eta", "total",
                              "currency", "refunded")}


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("lookup_order_status", "Get status, carrier, tracking and ETA of an order.",
         OrderArgs, _order, PolicyMode.auto, read_only=True, order_arg="order_id"),
    Tool("lookup_customer_account", "Get account status and subscription of the customer.",
         CustomerArgs, lambda ctx, a: ctx.adapters.accounts.get_account(a.customer_id),
         PolicyMode.auto, read_only=True, customer_arg="customer_id"),
    Tool("resend_invoice", "Email the invoice of an order to the customer's address on file.",
         OrderArgs,
         lambda ctx, a: ctx.adapters.orders.resend_invoice(a.order_id, ctx.customer.email or ""),
         PolicyMode.auto, order_arg="order_id"),
    Tool("reset_password_link", "Email a password-reset link to the address on file.",
         CustomerArgs,
         lambda ctx, a: ctx.adapters.accounts.send_password_reset(a.customer_id,
                                                                  ctx.customer.email or ""),
         PolicyMode.auto, customer_arg="customer_id"),
    Tool("update_shipping_address", "Change the delivery address of an order.",
         AddressArgs,
         lambda ctx, a: ctx.adapters.orders.update_shipping_address(a.order_id, a.address),
         PolicyMode.approval, order_arg="order_id"),
    Tool("issue_refund", "Refund an amount of an order to the original payment method.",
         RefundArgs, lambda ctx, a: ctx.adapters.orders.refund(a.order_id, a.amount),
         PolicyMode.approval, order_arg="order_id", amount_arg="amount"),
    Tool("cancel_subscription", "Cancel the customer's subscription at the end of the month.",
         CustomerArgs, lambda ctx, a: ctx.adapters.accounts.cancel_subscription(a.customer_id),
         PolicyMode.approval, customer_arg="customer_id"),
    Tool("close_ticket", "Close this ticket after the customer confirmed it is solved.",
         CloseArgs, lambda ctx, a: {"ticket_id": str(ctx.ticket.id), "closed": True},
         PolicyMode.auto),
]}
