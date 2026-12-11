"""Deterministic stand-in for tests and offline development (LLM_PROVIDER=fake)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.llm.base import LLMUsage, StructuredResult, T


@dataclass
class FakeCall:
    name: str
    system: str
    user: str


@dataclass
class FakeLLM:
    # name -> function(user_prompt) returning the schema instance or a dict for it.
    handlers: dict[str, Callable[[str], Any]] = field(default_factory=dict)
    model: str = "fake-model"
    calls: list[FakeCall] = field(default_factory=list)

    def structured(self, *, system: str, user: str, schema: type[T],
                   name: str) -> StructuredResult[T]:
        self.calls.append(FakeCall(name, system, user))
        if name not in self.handlers:
            raise AssertionError(f"FakeLLM has no handler for '{name}'")
        out = self.handlers[name](user)
        value = out if isinstance(out, schema) else schema.model_validate(out)
        usage = LLMUsage(model=self.model, prompt_tokens=100, completion_tokens=20,
                         cost_usd=Decimal("0.000027"), latency_ms=5)
        return StructuredResult(value=value, usage=usage)
