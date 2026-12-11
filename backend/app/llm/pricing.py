"""USD per 1M tokens (input, output). Update when prices change; unknown models cost 0
and log a warning so the gap is visible in analytics rather than silently wrong."""

import logging
from decimal import Decimal

log = logging.getLogger(__name__)

PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
    "gpt-4o": (Decimal("2.50"), Decimal("10.00")),
    "gpt-4.1-nano": (Decimal("0.10"), Decimal("0.40")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    "gpt-4.1": (Decimal("2.00"), Decimal("8.00")),
    "text-embedding-3-small": (Decimal("0.02"), Decimal("0")),
    "text-embedding-3-large": (Decimal("0.13"), Decimal("0")),
}
_warned: set[str] = set()


def cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
    # Dated snapshots ("gpt-4o-mini-2024-07-18") use the base model's price.
    key = next((m for m in sorted(PRICES, key=len, reverse=True) if model.startswith(m)), None)
    if key is None:
        if model not in _warned:
            log.warning("no price for model %s; cost recorded as 0", model)
            _warned.add(model)
        return Decimal("0")
    p_in, p_out = PRICES[key]
    total = (p_in * prompt_tokens + p_out * completion_tokens) / Decimal(1_000_000)
    return total.quantize(Decimal("0.000001"))
