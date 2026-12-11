"""In-memory mock of the store's systems, loaded from seed/fixtures/orders.json.

State changes (refunds, address changes) live in this process only: good enough for local
development and tests, not shared between the API and the worker.
"""

import copy
import json
import uuid
from pathlib import Path
from typing import Any

from app.tools.adapters.base import AdapterError, NotFound

FIXTURE = Path(__file__).resolve().parents[3] / "seed" / "fixtures" / "orders.json"
SUBSCRIPTIONS = {"C-001": {"plan": "Plus", "price": 99, "currency": "EGP", "active": True}}


class MockOrderSystem:
    def __init__(self, orders: list[dict] | None = None) -> None:
        data = orders if orders is not None else json.loads(FIXTURE.read_text())
        self.orders = {o["order_id"].upper(): copy.deepcopy(o) for o in data}
        self.refunds: list[dict] = []

    def get_order(self, order_id: str) -> dict[str, Any]:
        order = self.orders.get(order_id.strip().upper())
        if order is None:
            raise NotFound(f"order {order_id} not found")
        refunded = sum(r["amount"] for r in self.refunds if r["order_id"] == order["order_id"])
        return {**copy.deepcopy(order), "refunded": refunded}

    def resend_invoice(self, order_id: str, email: str) -> dict[str, Any]:
        order = self.get_order(order_id)
        return {"order_id": order["order_id"], "sent_to": email, "status": "queued"}

    def update_shipping_address(self, order_id: str, address: str) -> dict[str, Any]:
        order = self.get_order(order_id)
        if order["status"] in ("delivered", "cancelled"):
            raise AdapterError(f"order is {order['status']}; address cannot change")
        self.orders[order["order_id"]]["address"] = address
        return {"order_id": order["order_id"], "address": address,
                "note": "carrier notified" if order["status"] == "shipped" else "updated"}

    def refund(self, order_id: str, amount: float) -> dict[str, Any]:
        order = self.get_order(order_id)
        if amount <= 0 or amount + order["refunded"] > order["total"]:
            raise AdapterError("refund exceeds the order total")
        ref = {"refund_id": f"RF-{uuid.uuid4().hex[:8].upper()}", "order_id": order["order_id"],
               "amount": amount, "currency": order["currency"], "status": "processing"}
        self.refunds.append(ref)
        return ref


class MockAccountSystem:
    def __init__(self, customers: dict[str, dict] | None = None) -> None:
        self.subscriptions = copy.deepcopy(SUBSCRIPTIONS)
        self.customers = customers or {}

    def get_account(self, customer_external_id: str) -> dict[str, Any]:
        return {"customer_id": customer_external_id, "status": "active",
                "subscription": self.subscriptions.get(customer_external_id),
                "two_factor": False}

    def send_password_reset(self, customer_external_id: str, email: str) -> dict[str, Any]:
        return {"customer_id": customer_external_id, "sent_to": email,
                "expires_in_minutes": 30}

    def cancel_subscription(self, customer_external_id: str) -> dict[str, Any]:
        sub = self.subscriptions.get(customer_external_id)
        if not sub or not sub["active"]:
            raise AdapterError("no active subscription")
        sub["active"] = False
        return {"customer_id": customer_external_id, "plan": sub["plan"],
                "active_until": "end of current billing month"}
