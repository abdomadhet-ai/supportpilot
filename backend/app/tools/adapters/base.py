"""Interfaces to the store's own systems. Tools call these; nothing else does.

To connect a real system, implement these protocols (e.g. a Shopify or ERP adapter) and
return it from app.tools.adapters.get_adapters().
"""

from typing import Any, Protocol


class AdapterError(RuntimeError):
    pass


class NotFound(AdapterError):
    pass


class OrderSystem(Protocol):
    def get_order(self, order_id: str) -> dict[str, Any]: ...
    def resend_invoice(self, order_id: str, email: str) -> dict[str, Any]: ...
    def update_shipping_address(self, order_id: str, address: str) -> dict[str, Any]: ...
    def refund(self, order_id: str, amount: float) -> dict[str, Any]: ...


class AccountSystem(Protocol):
    def get_account(self, customer_external_id: str) -> dict[str, Any]: ...
    def send_password_reset(self, customer_external_id: str, email: str) -> dict[str, Any]: ...
    def cancel_subscription(self, customer_external_id: str) -> dict[str, Any]: ...
