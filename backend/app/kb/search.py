"""Hybrid search: vector similarity (pgvector) + keyword match (Postgres full text),
merged with Reciprocal Rank Fusion. Only current versions of indexed documents are searched.
Tenant filtering is applied automatically by the ORM session (app.db.tenancy)."""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import KBDocStatus
from app.db.models import KBChunk, KBDocument
from app.llm.embeddings import EmbeddingProvider, get_embedder

CANDIDATES = 20
RRF_K = 60
_WORDS = re.compile(r"\w{2,}", re.UNICODE)


def keyword_query(text: str) -> str:
    """Any-word query for websearch_to_tsquery ('a or b or c'); ranking rewards more matches.
    The default (all words required) almost never matches a whole customer message."""
    words = list(dict.fromkeys(w.lower() for w in _WORDS.findall(text)))[:40]
    return " or ".join(words)


@dataclass
class SearchHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    content: str
    # Cosine similarity of the query and the chunk (0..1); the relevance threshold uses it.
    similarity: float
    keyword_rank: float | None
    score: float  # fused RRF score, used for ordering

    def citation(self) -> dict:
        return {"document_id": str(self.document_id), "chunk_id": str(self.chunk_id),
                "title": self.title, "similarity": round(self.similarity, 3)}


def hybrid_search(db: Session, query: str, *, k: int = 5,
                  embedder: EmbeddingProvider | None = None) -> list[SearchHit]:
    query = query.strip()[:4000]
    if not query:
        return []
    embedder = embedder or get_embedder()
    qvec = embedder.embed([query]).vectors[0]
    current = (KBDocument.is_current.is_(True)) & (KBDocument.status == KBDocStatus.indexed)

    distance = KBChunk.embedding.cosine_distance(qvec)
    vector_rows = db.execute(
        select(KBChunk.id, distance.label("d"))
        .join(KBDocument, KBDocument.id == KBChunk.document_id)
        .where(current, KBChunk.embedding.is_not(None))
        .order_by(distance).limit(CANDIDATES)
    ).all()

    tsq = func.websearch_to_tsquery("simple", keyword_query(query))
    rank = func.ts_rank_cd(KBChunk.search_tsv, tsq)
    keyword_rows = db.execute(
        select(KBChunk.id, rank.label("r"))
        .join(KBDocument, KBDocument.id == KBChunk.document_id)
        .where(current, KBChunk.search_tsv.op("@@")(tsq))
        .order_by(rank.desc()).limit(CANDIDATES)
    ).all()

    fused: dict[uuid.UUID, float] = {}
    for pos, row in enumerate(vector_rows):
        fused[row.id] = fused.get(row.id, 0) + 1 / (RRF_K + pos + 1)
    for pos, row in enumerate(keyword_rows):
        fused[row.id] = fused.get(row.id, 0) + 1 / (RRF_K + pos + 1)
    if not fused:
        return []

    top = sorted(fused, key=fused.get, reverse=True)[:k]
    sims = {r.id: 1 - float(r.d) for r in vector_rows}
    kw = {r.id: float(r.r) for r in keyword_rows}
    rows = db.execute(
        select(KBChunk, KBDocument.title, distance.label("d"))
        .join(KBDocument, KBDocument.id == KBChunk.document_id)
        .where(KBChunk.id.in_(top))
    ).all()
    by_id = {r.KBChunk.id: r for r in rows}
    hits = []
    for cid in top:
        r = by_id[cid]
        hits.append(SearchHit(
            chunk_id=cid, document_id=r.KBChunk.document_id, title=r.title,
            content=r.KBChunk.content, similarity=sims.get(cid, 1 - float(r.d)),
            keyword_rank=kw.get(cid), score=fused[cid],
        ))
    return hits
