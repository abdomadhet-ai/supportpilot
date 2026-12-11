import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.deps import any_staff, supervisor_or_admin
from app.db.enums import ActorType, Category, KBDocStatus, KBSourceType
from app.db.models import KBChunk, KBDocument, KBGap, User
from app.db.session import get_db
from app.kb import indexing
from app.kb.parsing import UnsupportedFile, extract_text
from app.kb.search import hybrid_search
from app.workers import enqueue

router = APIRouter(prefix="/kb", tags=["knowledge base"])


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    source_type: KBSourceType
    source_uri: str | None
    mime_type: str | None
    language: str | None
    tags: list[str]
    status: KBDocStatus
    version: int
    is_current: bool
    previous_version_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    chunk_count: int = 0


class DocumentDetail(DocumentOut):
    raw_text: str | None
    versions: list[DocumentOut] = []


class FAQCreate(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    answer: str = Field(min_length=1, max_length=20_000)
    language: str | None = Field(default=None, pattern="^(ar|en)$")
    tags: list[str] = Field(default_factory=list, max_length=20)


class URLCreate(BaseModel):
    url: str = Field(pattern=r"^https?://", max_length=1000)
    title: str | None = Field(default=None, max_length=300)
    language: str | None = Field(default=None, pattern="^(ar|en)$")


class GapOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ticket_id: uuid.UUID | None
    query: str
    category: Category | None
    best_score: float | None
    resolved: bool
    created_at: datetime


def _tags(raw: str | None) -> list[str]:
    return [t.strip() for t in (raw or "").split(",") if t.strip()][:20]


def _out(db: Session, doc: KBDocument) -> DocumentOut:
    out = DocumentOut.model_validate(doc)
    out.chunk_count = db.scalar(select(func.count()).select_from(KBChunk)
                                .where(KBChunk.document_id == doc.id)) or 0
    return out


def _get(db: Session, doc_id: uuid.UUID) -> KBDocument:
    doc = db.scalar(select(KBDocument).where(KBDocument.id == doc_id))
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


def _queue(db: Session, doc: KBDocument) -> None:
    db.commit()
    enqueue.enqueue_kb_index(doc.tenant_id, doc.id)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(include_history: bool = False, _: User = Depends(any_staff),
                   db: Session = Depends(get_db)):
    q = select(KBDocument).order_by(KBDocument.title, KBDocument.version.desc())
    if not include_history:
        q = q.where(KBDocument.is_current.is_(True))
    return [_out(db, d) for d in db.scalars(q)]


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: uuid.UUID, _: User = Depends(any_staff), db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    detail = DocumentDetail.model_validate({**_out(db, doc).model_dump(),
                                            "raw_text": doc.raw_text})
    # Walk back through previous versions.
    prev, seen = doc.previous_version_id, 0
    while prev and seen < 50:
        p = _get(db, prev)
        detail.versions.append(_out(db, p))
        prev, seen = p.previous_version_id, seen + 1
    return detail


@router.post("/documents", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=300),
    language: str | None = Form(default=None, pattern="^(ar|en)$"),
    tags: str | None = Form(default=None, max_length=500),
    replaces: uuid.UUID | None = Form(default=None, description="Upload as a new version of"),
    user: User = Depends(supervisor_or_admin),
    db: Session = Depends(get_db),
):
    data = await file.read()
    try:
        text, mime = extract_text(file.filename or "upload.txt", data)
    except UnsupportedFile as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
    previous = _get(db, replaces) if replaces else None
    if previous is not None and not previous.is_current:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only the current version can be replaced")
    doc = indexing.create_document(
        db, title=title or (previous.title if previous else None) or file.filename or "Untitled",
        text=text, source_type=KBSourceType.upload, source_uri=file.filename, mime_type=mime,
        language=language or (previous.language if previous else None),
        tags=_tags(tags) or (previous.tags if previous else []), previous=previous,
        actor_user_id=user.id,
    )
    _queue(db, doc)
    return _out(db, doc)


@router.post("/faq", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
def add_faq(body: FAQCreate, user: User = Depends(supervisor_or_admin),
            db: Session = Depends(get_db)):
    doc = indexing.create_document(
        db, title=body.question, text=f"# {body.question}\n\n{body.answer}",
        source_type=KBSourceType.faq, mime_type="text/markdown", language=body.language,
        tags=body.tags, actor_user_id=user.id)
    _queue(db, doc)
    return _out(db, doc)


@router.post("/urls", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
def add_url(body: URLCreate, user: User = Depends(supervisor_or_admin),
            db: Session = Depends(get_db)):
    """Stub: the URL is recorded; fetching and indexing pages is not built yet."""
    doc = KBDocument(title=body.title or body.url, source_type=KBSourceType.url,
                     source_uri=body.url, language=body.language, status=KBDocStatus.pending)
    db.add(doc)
    db.flush()
    audit.record(db, event="kb.url_added", entity_type="kb_document", entity_id=doc.id,
                 actor_type=ActorType.user, actor_user_id=user.id, payload={"url": body.url})
    db.commit()
    return _out(db, doc)


@router.post("/documents/{doc_id}/reindex", response_model=DocumentOut,
             status_code=status.HTTP_202_ACCEPTED)
def reindex(doc_id: uuid.UUID, user: User = Depends(supervisor_or_admin),
            db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    if doc.source_type == KBSourceType.url and not doc.raw_text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "URL fetching is not implemented yet")
    doc.status = KBDocStatus.pending
    audit.record(db, event="kb.reindex_requested", entity_type="kb_document", entity_id=doc.id,
                 actor_type=ActorType.user, actor_user_id=user.id)
    _queue(db, doc)
    return _out(db, doc)


@router.post("/documents/{doc_id}/archive", response_model=DocumentOut)
def archive(doc_id: uuid.UUID, user: User = Depends(supervisor_or_admin),
            db: Session = Depends(get_db)):
    """Stop using a document in answers. It and its history stay stored."""
    doc = _get(db, doc_id)
    doc.is_current = False
    audit.record(db, event="kb.document_archived", entity_type="kb_document", entity_id=doc.id,
                 actor_type=ActorType.user, actor_user_id=user.id)
    db.commit()
    return _out(db, doc)


@router.get("/search")
def search(q: str = Query(min_length=2, max_length=2000), k: int = Query(5, ge=1, le=20),
           _: User = Depends(any_staff), db: Session = Depends(get_db)):
    return [{**h.citation(), "content": h.content, "score": round(h.score, 5),
             "keyword_rank": h.keyword_rank} for h in hybrid_search(db, q, k=k)]


@router.get("/gaps", response_model=list[GapOut])
def gaps(include_resolved: bool = False, _: User = Depends(supervisor_or_admin),
         db: Session = Depends(get_db)):
    q = select(KBGap).order_by(KBGap.created_at.desc()).limit(500)
    if not include_resolved:
        q = q.where(KBGap.resolved.is_(False))
    return list(db.scalars(q))


@router.post("/gaps/{gap_id}/resolve", response_model=GapOut)
def resolve_gap(gap_id: uuid.UUID, user: User = Depends(supervisor_or_admin),
                db: Session = Depends(get_db)):
    gap = db.scalar(select(KBGap).where(KBGap.id == gap_id))
    if gap is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Gap not found")
    gap.resolved = True
    audit.record(db, event="kb.gap_resolved", entity_type="kb_gap", entity_id=gap.id,
                 actor_type=ActorType.user, actor_user_id=user.id)
    db.commit()
    return gap
