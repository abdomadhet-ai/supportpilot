from dataclasses import dataclass
from functools import lru_cache

from app.tools.adapters.base import AccountSystem, OrderSystem
from app.tools.adapters.mock import MockAccountSystem, MockOrderSystem


@dataclass
class Adapters:
    orders: OrderSystem
    accounts: AccountSystem


@lru_cache
def get_adapters() -> Adapters:
    # Swap the mocks for real adapters here (per tenant, if tenants use different systems).
    return Adapters(orders=MockOrderSystem(), accounts=MockAccountSystem())
