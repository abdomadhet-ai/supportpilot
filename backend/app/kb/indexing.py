"""Create, version and index knowledge-base documents."""

import hashlib
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import audit
from app.db.enums import ActorType, KBDocStatus, KBSourceType
from app.db.models import KBChunk, KBDocument
from app.kb.chunking import chunk_text
from app.llm.embeddings import EmbeddingProvider, get_embedder


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def create_document(db: Session, *, title: str, text: str, source_type: KBSourceType,
                    source_uri: str | None = None, mime_type: str | None = None,
                    language: str | None = None, tags: list[str] | None = None,
                    previous: KBDocument | None = None,
                    actor_user_id: uuid.UUID | None = None) -> KBDocument:
    """Store a document (status pending). With `previous`, it becomes the new version and the
    old one is kept but no longer searched."""
    doc = KBDocument(
        title=title, source_type=source_type, source_uri=source_uri, mime_type=mime_type,
        language=language, tags=tags or [], raw_text=text, content_hash=content_hash(text),
        status=KBDocStatus.pending, version=1, is_current=True,
    )
    if previous is not None:
        doc.version = previous.version + 1
        doc.previous_version_id = previous.id
        previous.is_current = False
    db.add(doc)
    db.flush()
    audit.record(db, event="kb.document_created" if previous is None else "kb.document_versioned",
                 entity_type="kb_document", entity_id=doc.id,
                 actor_type=ActorType.user if actor_user_id else ActorType.system,
                 actor_user_id=actor_user_id,
                 payload={"title": title, "version": doc.version, "source": source_type.value})
    return doc


def index_document(db: Session, doc: KBDocument,
                   embedder: EmbeddingProvider | None = None) -> int:
    """(Re)build the chunks and embeddings of one document. Returns the chunk count."""
    embedder = embedder or get_embedder()
    if not doc.raw_text:
        doc.status = KBDocStatus.failed
        return 0
    chunks = chunk_text(doc.raw_text, title=doc.title)
    result = embedder.embed([c.content for c in chunks])
    db.execute(delete(KBChunk).where(KBChunk.document_id == doc.id))
    for c, vec in zip(chunks, result.vectors, strict=True):
        db.add(KBChunk(
            tenant_id=doc.tenant_id, document_id=doc.id, chunk_index=c.index,
            content=c.content, embedding=vec, token_count=len(c.content) // 4,
            meta={"heading": c.heading, "language": doc.language, "tags": doc.tags},
        ))
    doc.status = KBDocStatus.indexed
    audit.record(db, event="kb.document_indexed", entity_type="kb_document", entity_id=doc.id,
                 payload={"chunks": len(chunks), "embedding_model": result.usage.model,
                          "tokens": result.usage.prompt_tokens,
                          "cost_usd": str(result.usage.cost_usd)})
    db.flush()
    return len(chunks)


def pending_documents(db: Session) -> list[KBDocument]:
    return list(db.scalars(select(KBDocument).where(KBDocument.is_current.is_(True),
                                                    KBDocument.status == KBDocStatus.pending)))
