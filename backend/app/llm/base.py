"""Provider-neutral LLM interface. Pipeline steps depend on this, never on a vendor SDK."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMNotConfigured(LLMError):
    """No API key / unknown provider. Not retried: needs a config change."""


class LLMRefused(LLMError):
    """The model declined to answer (safety refusal)."""


@dataclass
class LLMUsage:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0


@dataclass
class StructuredResult(Generic[T]):
    value: T
    usage: LLMUsage


class LLMProvider(Protocol):
    model: str

    def structured(self, *, system: str, user: str, schema: type[T],
                   name: str) -> StructuredResult[T]:
        """Return an instance of `schema`, produced with the provider's JSON-schema mode.
        Never parse free text: if the provider cannot guarantee the schema, raise."""
        ...
