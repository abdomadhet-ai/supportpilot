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


def simulated_llm(latency_ms: int = 0) -> FakeLLM:
    """Offline model for demos and load tests (LLM_PROVIDER=fake).

    Answers from keywords, sleeps latency_ms per call to mimic a real API. Not for quality
    measurements - use `make eval` with a real model for those.
    """
    import re
    import time

    def latest(user: str) -> str:
        msgs = re.findall(r"<message[^>]*>(.*?)</message>", user, flags=re.S)
        text = (msgs[-1] if msgs else user).lower()
        return re.sub("[أإآ]", "ا", text)  # one alef, so keywords match any spelling

    def classify(user: str) -> dict:
        text = latest(user)
        category = next((c for c, words in [
            ("refund", ("refund", "استرداد", "ارجع")),
            ("shipping", ("order", "ship", "شحن", "اوردر")),
            ("account_access", ("password", "login", "باسورد")), ("billing", ("invoice", "فاتورة")),
        ] if any(w in text for w in words)), "general")
        return {"category": category, "sentiment": "neutral",
                "language": "ar" if re.search(r"[؀-ۿ]", text) else "en",
                "intent": f"{category} question", "summary": "Customer asks a question.",
                "suggested_priority": "medium", "priority_reason": "simulated",
                "flags": {"legal_threat": False, "safety_risk": False, "violence_threat": False,
                          "fraud_or_account_takeover": False, "security_breach": False,
                          "wants_human": False},
                "refund_amount": None, "confidence": 0.9}

    def actions(user: str) -> dict:
        m = re.search(r"ORD-\d{4}", user)
        calls = [{"tool": "lookup_order_status", "order_id": m.group(0)}] if m else []
        return {"calls": calls, "reason": "simulated"}

    def draft(user: str) -> dict:
        ids = re.findall(r'id="([ST]\d+)"', user)
        return {"reply": "Thanks for reaching out. (simulated reply)", "answerable": bool(ids),
                "cited_sources": ids[:1], "confidence": 0.9 if ids else 0.2, "reason": "simulated"}

    def slow(fn: Callable[[str], Any]) -> Callable[[str], Any]:
        def run(user: str) -> Any:
            if latency_ms:
                time.sleep(latency_ms / 1000)
            return fn(user)
        return run

    llm = FakeLLM(handlers={"classify": slow(classify), "actions": slow(actions),
                            "draft": slow(draft)}, model="simulated")
    llm.calls = _NoHistory()  # a long-running worker must not keep every prompt
    return llm


class _NoHistory(list):
    def append(self, _item) -> None:
        pass
