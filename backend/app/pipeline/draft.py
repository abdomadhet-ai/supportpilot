"""Step 7: draft a reply grounded in the retrieved sources and tool results, with citations
and confidence."""

import json

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import MessageDirection, ReplyStatus
from app.db.models import Message, SuggestedReply
from app.kb.search import SearchHit
from app.llm.base import LLMProvider, LLMRefused
from app.llm.factory import get_llm
from app.llm.prompts import DRAFT_SYSTEM, draft_user_prompt
from app.pipeline.classify import ClassificationOutput
from app.pipeline.context import PipelineContext, StepResult

HISTORY_LIMIT = 10
# A reply that cites no valid source cannot be more confident than this.
UNCITED_CONFIDENCE_CAP = 0.3


class DraftOutput(BaseModel):
    reply: str
    answerable: bool
    cited_sources: list[str]
    confidence: float = Field(description="0..1")
    reason: str


def restore_placeholders(text: str, mapping: dict[str, str]) -> str:
    for placeholder, value in mapping.items():
        text = text.replace(placeholder, value)
    return text


class DraftStep:
    name = "draft"

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self._llm = llm

    @property
    def llm(self) -> LLMProvider:
        return self._llm or get_llm()

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        sources: list[SearchHit] = ctx.data.get("sources") or []
        tool_results = ctx.data.get("tool_results") or []
        pending = ctx.data.get("pending_actions") or []
        if not (sources or tool_results or pending):
            # Nothing to ground a reply on: a person answers (see route step).
            return StepResult("skipped_no_sources")
        out: ClassificationOutput = ctx.data["classification"]

        history = db.scalars(
            select(Message)
            .where(Message.ticket_id == ctx.ticket.id,
                   Message.direction != MessageDirection.internal_note)
            .order_by(Message.created_at.desc()).limit(HISTORY_LIMIT)
        ).all()
        convo = [("customer" if m.direction == MessageDirection.inbound else "support",
                  m.body_redacted or "[not available]") for m in reversed(history)]
        ids = {f"S{i + 1}": h for i, h in enumerate(sources)}
        tools = {f"T{i + 1}": a for i, a in enumerate(tool_results)}
        prompt = draft_user_prompt(
            convo, [(sid, h.title, h.content) for sid, h in ids.items()],
            out.language, out.summary,
            tool_results=[(tid, a.tool, json.dumps(a.outputs, ensure_ascii=False))
                          for tid, a in tools.items()],
            pending=[f"{a.tool} {json.dumps(a.inputs, ensure_ascii=False)}" for a in pending])

        llm = self.llm
        try:
            res = llm.structured(system=DRAFT_SYSTEM, user=prompt, schema=DraftOutput,
                                 name="draft")
        except LLMRefused:
            return StepResult("refused")
        d, usage = res.value, res.usage

        cited_ids = list(dict.fromkeys(d.cited_sources))
        cited = [ids[s] for s in cited_ids if s in ids]
        cited_tools = [tools[s] for s in cited_ids if s in tools]
        confidence = min(max(d.confidence, 0.0), 1.0)
        if not (cited or cited_tools) or not d.answerable:
            confidence = min(confidence, UNCITED_CONFIDENCE_CAP)

        reply = SuggestedReply(
            ticket_id=ctx.ticket.id, message_id=ctx.message.id,
            body=restore_placeholders(d.reply.strip(), ctx.data.get("pii_mapping", {})),
            citations=[h.citation() for h in cited]
            + [{"action_id": str(a.id), "tool": a.tool, "title": a.tool} for a in cited_tools],
            confidence=confidence,
            status=ReplyStatus.draft, model=usage.model, prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens, cost_usd=usage.cost_usd,
            latency_ms=usage.latency_ms,
        )
        # Older drafts for this ticket are superseded.
        for old in db.scalars(select(SuggestedReply).where(
                SuggestedReply.ticket_id == ctx.ticket.id,
                SuggestedReply.status == ReplyStatus.draft)):
            old.status = ReplyStatus.discarded
        db.add(reply)
        db.flush()
        ctx.data["draft"] = reply
        ctx.data["draft_answerable"] = d.answerable
        return StepResult("drafted", details={
            "reply_id": str(reply.id), "confidence": confidence, "answerable": d.answerable,
            "cited": [h.title for h in cited] + [a.tool for a in cited_tools],
            "reason": d.reason,
            "tokens": usage.prompt_tokens + usage.completion_tokens,
            "cost_usd": str(usage.cost_usd), "latency_ms": usage.latency_ms,
        })
