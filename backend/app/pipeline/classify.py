"""Step 3: classify the latest customer message with a structured LLM output."""

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import Category, MessageDirection, Priority, Sentiment
from app.db.models import Classification, Message
from app.llm.base import LLMProvider, LLMRefused, LLMUsage
from app.llm.factory import get_llm
from app.llm.prompts import CLASSIFY_SYSTEM, classify_user_prompt
from app.pipeline.context import PipelineContext, StepResult

HISTORY_LIMIT = 10
MESSAGE_CHAR_LIMIT = 4000


class ClassificationFlags(BaseModel):
    legal_threat: bool
    safety_risk: bool
    violence_threat: bool
    fraud_or_account_takeover: bool
    security_breach: bool
    wants_human: bool


class ClassificationOutput(BaseModel):
    """What the model returns. No defaults: OpenAI strict mode needs every field."""

    category: Category
    sentiment: Sentiment
    language: str = Field(description="ISO 639-1, 'ar' for any Arabic")
    intent: str
    summary: str
    suggested_priority: Priority
    priority_reason: str
    flags: ClassificationFlags
    refund_amount: float | None
    confidence: float = Field(description="0..1")


def _fallback(reason: str) -> ClassificationOutput:
    """Used when the model refuses: low confidence makes the ticket go to a person."""
    return ClassificationOutput(
        category=Category.general, sentiment=Sentiment.neutral, language="und",
        intent="unknown", summary=f"Automatic classification unavailable ({reason}).",
        suggested_priority=Priority.medium, priority_reason="not classified",
        flags=ClassificationFlags(legal_threat=False, safety_risk=False, violence_threat=False,
                                  fraud_or_account_takeover=False, security_breach=False,
                                  wants_human=False),
        refund_amount=None, confidence=0.0,
    )


class ClassifyStep:
    name = "classify"

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self._llm = llm

    @property
    def llm(self) -> LLMProvider:
        return self._llm or get_llm()

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        history = db.scalars(
            select(Message)
            .where(Message.ticket_id == ctx.ticket.id,
                   Message.direction != MessageDirection.internal_note,
                   Message.created_at <= ctx.message.created_at)
            .order_by(Message.created_at.desc()).limit(HISTORY_LIMIT)
        ).all()
        convo = [
            ("customer" if m.direction == MessageDirection.inbound else "support",
             (m.body_redacted if m.body_redacted is not None else "[not available]")
             [:MESSAGE_CHAR_LIMIT])
            for m in reversed(history)
        ]
        customer = {"tier": ctx.customer.tier.value,
                    "preferred_language": ctx.customer.language}
        llm = self.llm
        try:
            result = llm.structured(system=CLASSIFY_SYSTEM,
                                    user=classify_user_prompt(convo, customer),
                                    schema=ClassificationOutput, name="classify")
            out, usage = result.value, result.usage
        except LLMRefused:
            out, usage = _fallback("model refused"), LLMUsage(model=llm.model)

        out.confidence = min(max(out.confidence, 0.0), 1.0)
        language = (out.language or "und").lower()[:8]
        row = Classification(
            ticket_id=ctx.ticket.id, message_id=ctx.message.id,
            category=out.category, sentiment=out.sentiment, language=language,
            intent=out.intent[:200], confidence=out.confidence,
            priority=out.suggested_priority, priority_reason=out.priority_reason,
            model=usage.model, prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens, cost_usd=usage.cost_usd,
            latency_ms=usage.latency_ms,
        )
        db.add(row)
        ticket = ctx.ticket
        ticket.category, ticket.sentiment, ticket.language = out.category, out.sentiment, language
        if ctx.customer.language is None and language in ("ar", "en"):
            ctx.customer.language = language
        db.flush()

        ctx.data["classification"] = out
        ctx.data["classification_row"] = row
        return StepResult(out.category.value, details={
            "category": out.category.value, "sentiment": out.sentiment.value,
            "language": language, "confidence": out.confidence,
            "model_priority": out.suggested_priority.value,
            "flags": [k for k, v in out.flags.model_dump().items() if v],
            "tokens": usage.prompt_tokens + usage.completion_tokens,
            "cost_usd": str(usage.cost_usd), "latency_ms": usage.latency_ms,
        })

