"""Step 6: find knowledge-base passages for the latest message; record a gap if none fit."""

from sqlalchemy.orm import Session

from app.db.models import KBGap
from app.kb.search import hybrid_search
from app.llm.embeddings import EmbeddingProvider
from app.pipeline.classify import ClassificationOutput
from app.pipeline.context import PipelineContext, StepResult

TOP_K = 5


class RetrieveStep:
    name = "retrieve"

    def __init__(self, embedder: EmbeddingProvider | None = None) -> None:
        self._embedder = embedder

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        out: ClassificationOutput | None = ctx.data.get("classification")
        # Masked text only: the query is sent to the embedding API.
        text = ctx.message.body_redacted or ""
        query = f"{text}\n{out.intent}. {out.summary}" if out else text
        hits = hybrid_search(db, query, k=TOP_K, embedder=self._embedder)
        threshold = ctx.settings.kb_min_relevance
        relevant = [h for h in hits if h.similarity >= threshold]
        ctx.data["sources"] = relevant
        best = max((h.similarity for h in hits), default=None)

        if not relevant:
            db.add(KBGap(ticket_id=ctx.ticket.id, query=text[:2000],
                         category=out.category if out else None, best_score=best))
            db.flush()
            ctx.data["no_sources"] = True
            return StepResult("no_relevant_sources", details={
                "best_similarity": round(best, 3) if best is not None else None,
                "threshold": threshold})
        return StepResult("found", details={
            "sources": [h.citation() for h in relevant], "threshold": threshold})
