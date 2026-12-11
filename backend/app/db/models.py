"""All database tables. Every tenant-owned table uses TenantScopedMixin."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TenantScopedMixin, TimestampMixin, str_enum
from app.db.enums import (
    ActionStatus,
    ActorType,
    Category,
    ChannelType,
    CustomerTier,
    InboundStatus,
    KBDocStatus,
    KBSourceType,
    MessageDirection,
    PolicyMode,
    Priority,
    ReplyStatus,
    Role,
    Sentiment,
    TicketStatus,
)

# Fixed by the initial migration; changing the embedding model's size needs a migration.
EMBEDDING_DIM = 1536

JSONDict = dict[str, Any]


def _fk(table: str, nullable: bool = False, ondelete: str | None = "CASCADE"):
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{table}.id", ondelete=ondelete), nullable=nullable,
        index=True,
    )


def _updated_at():
    return mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Tenant(IdMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    # Tunable thresholds: auto-send confidence, refund limit, repeat-contact count, categories...
    settings: Mapped[JSONDict] = mapped_column(JSONB, default=dict, server_default="{}")


class User(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    email: Mapped[str] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(str_enum(Role))
    team: Mapped[str | None] = mapped_column(String(64))
    preferred_locale: Mapped[str] = mapped_column(String(8), default="ar")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Customer(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "external_id"),)

    external_id: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320), index=True)
    phone: Mapped[str | None] = mapped_column(String(32))
    tier: Mapped[CustomerTier] = mapped_column(
        str_enum(CustomerTier), default=CustomerTier.standard
    )
    language: Mapped[str | None] = mapped_column(String(8))
    attributes: Mapped[JSONDict] = mapped_column(JSONB, default=dict, server_default="{}")


class Channel(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "channels"

    type: Mapped[ChannelType] = mapped_column(str_enum(ChannelType))
    name: Mapped[str] = mapped_column(String(120))
    config: Mapped[JSONDict] = mapped_column(JSONB, default=dict, server_default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Ticket(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_inbox", "tenant_id", "status", "priority", "sla_first_response_due_at"),
        Index("ix_tickets_thread", "tenant_id", "channel_id", "thread_key"),
    )

    customer_id: Mapped[uuid.UUID] = _fk("customers")
    # NO ACTION (not RESTRICT) so deleting a whole tenant can cascade through both tables.
    channel_id: Mapped[uuid.UUID] = _fk("channels", ondelete=None)
    subject: Mapped[str | None] = mapped_column(String(300))
    # Conversation identifier from the channel (email thread id, chat session id...).
    thread_key: Mapped[str | None] = mapped_column(String(256))
    status: Mapped[TicketStatus] = mapped_column(str_enum(TicketStatus), default=TicketStatus.new)
    category: Mapped[Category | None] = mapped_column(str_enum(Category))
    priority: Mapped[Priority | None] = mapped_column(str_enum(Priority))
    priority_reason: Mapped[str | None] = mapped_column(Text)
    sentiment: Mapped[Sentiment | None] = mapped_column(str_enum(Sentiment))
    language: Mapped[str | None] = mapped_column(String(8))
    team: Mapped[str | None] = mapped_column(String(64))
    assignee_id: Mapped[uuid.UUID | None] = _fk("users", nullable=True, ondelete="SET NULL")
    sla_first_response_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_resolution_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _updated_at()

    customer: Mapped[Customer] = relationship()
    channel: Mapped[Channel] = relationship()
    messages: Mapped[list["Message"]] = relationship(
        back_populates="ticket", order_by="Message.created_at"
    )


class Message(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("tenant_id", "dedup_hash"),)

    ticket_id: Mapped[uuid.UUID] = _fk("tickets")
    direction: Mapped[MessageDirection] = mapped_column(str_enum(MessageDirection))
    author_type: Mapped[ActorType] = mapped_column(str_enum(ActorType))
    author_user_id: Mapped[uuid.UUID | None] = _fk("users", nullable=True, ondelete="SET NULL")
    body: Mapped[str] = mapped_column(Text)
    # Same text with personal data masked; this is what the LLM sees.
    body_redacted: Mapped[str | None] = mapped_column(Text)
    external_message_id: Mapped[str | None] = mapped_column(String(256))
    dedup_hash: Mapped[str | None] = mapped_column(String(64))
    attachments: Mapped[list[JSONDict]] = mapped_column(JSONB, default=list, server_default="[]")

    ticket: Mapped[Ticket] = relationship(back_populates="messages")


class Classification(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "classifications"

    ticket_id: Mapped[uuid.UUID] = _fk("tickets")
    message_id: Mapped[uuid.UUID] = _fk("messages")
    category: Mapped[Category] = mapped_column(str_enum(Category))
    sentiment: Mapped[Sentiment] = mapped_column(str_enum(Sentiment))
    language: Mapped[str] = mapped_column(String(8))
    intent: Mapped[str] = mapped_column(String(200))
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    sensitivity_reasons: Mapped[list[str]] = mapped_column(JSONB, default=list)
    priority: Mapped[Priority | None] = mapped_column(str_enum(Priority))
    priority_reason: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    model: Mapped[str] = mapped_column(String(100))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)


class KBDocument(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "kb_documents"
    __table_args__ = (Index("ix_kb_documents_current", "tenant_id", "is_current"),)

    title: Mapped[str] = mapped_column(String(300))
    source_type: Mapped[KBSourceType] = mapped_column(str_enum(KBSourceType))
    source_uri: Mapped[str | None] = mapped_column(String(1000))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    language: Mapped[str | None] = mapped_column(String(8))
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    raw_text: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[KBDocStatus] = mapped_column(str_enum(KBDocStatus), default=KBDocStatus.pending)
    # Versioning: a re-upload creates a new row; the old one keeps is_current = False.
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    previous_version_id: Mapped[uuid.UUID | None] = _fk(
        "kb_documents", nullable=True, ondelete="SET NULL"
    )
    updated_at: Mapped[datetime] = _updated_at()


class KBChunk(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        Index(
            "ix_kb_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_kb_chunks_search_tsv", "search_tsv", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = _fk("kb_documents")
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # 'simple' config: no stemming, works for Arabic and English keyword matching.
    search_tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', content)", persisted=True)
    )
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[JSONDict] = mapped_column(JSONB, default=dict, server_default="{}")


class KBGap(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    """A question the knowledge base had no good answer for."""

    __tablename__ = "kb_gaps"

    ticket_id: Mapped[uuid.UUID | None] = _fk("tickets", nullable=True, ondelete="SET NULL")
    query: Mapped[str] = mapped_column(Text)
    category: Mapped[Category | None] = mapped_column(str_enum(Category))
    best_score: Mapped[float | None] = mapped_column(Float)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class SuggestedReply(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "suggested_replies"

    ticket_id: Mapped[uuid.UUID] = _fk("tickets")
    message_id: Mapped[uuid.UUID | None] = _fk("messages", nullable=True)
    body: Mapped[str] = mapped_column(Text)
    # [{"document_id": ..., "chunk_id": ..., "title": ...}]
    citations: Mapped[list[JSONDict]] = mapped_column(JSONB, default=list)
    confidence: Mapped[float] = mapped_column(Float)
    status: Mapped[ReplyStatus] = mapped_column(str_enum(ReplyStatus), default=ReplyStatus.draft)
    final_body: Mapped[str | None] = mapped_column(Text)
    edited_by_user_id: Mapped[uuid.UUID | None] = _fk("users", nullable=True, ondelete="SET NULL")
    model: Mapped[str] = mapped_column(String(100))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)


class Action(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "actions"

    ticket_id: Mapped[uuid.UUID | None] = _fk("tickets", nullable=True)
    tool: Mapped[str] = mapped_column(String(100))
    inputs: Mapped[JSONDict] = mapped_column(JSONB, default=dict)
    outputs: Mapped[JSONDict | None] = mapped_column(JSONB)
    status: Mapped[ActionStatus] = mapped_column(str_enum(ActionStatus))
    policy_decision: Mapped[PolicyMode] = mapped_column(str_enum(PolicyMode))
    policy_reason: Mapped[str | None] = mapped_column(Text)
    requested_by_type: Mapped[ActorType] = mapped_column(str_enum(ActorType))
    requested_by_user_id: Mapped[uuid.UUID | None] = _fk(
        "users", nullable=True, ondelete="SET NULL"
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = _fk(
        "users", nullable=True, ondelete="SET NULL"
    )
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class ActionPolicy(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "action_policies"
    __table_args__ = (UniqueConstraint("tenant_id", "tool"),)

    tool: Mapped[str] = mapped_column(String(100))
    mode: Mapped[PolicyMode] = mapped_column(str_enum(PolicyMode))
    # e.g. {"max_amount": 500, "forbidden_above": 2000, "requires_identity_check": true}
    limits: Mapped[JSONDict] = mapped_column(JSONB, default=dict, server_default="{}")


class Escalation(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "escalations"

    ticket_id: Mapped[uuid.UUID] = _fk("tickets")
    reason_code: Mapped[str] = mapped_column(String(64))
    reason_detail: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    team: Mapped[str | None] = mapped_column(String(64))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_entity", "tenant_id", "entity_type", "entity_id"),)

    ticket_id: Mapped[uuid.UUID | None] = _fk("tickets", nullable=True, ondelete="SET NULL")
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    event: Mapped[str] = mapped_column(String(100))
    actor_type: Mapped[ActorType] = mapped_column(str_enum(ActorType))
    actor_user_id: Mapped[uuid.UUID | None] = _fk("users", nullable=True, ondelete="SET NULL")
    payload: Mapped[JSONDict] = mapped_column(JSONB, default=dict)


class SLAPolicy(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "sla_policies"
    __table_args__ = (UniqueConstraint("tenant_id", "customer_tier", "priority"),)

    customer_tier: Mapped[CustomerTier] = mapped_column(str_enum(CustomerTier))
    priority: Mapped[Priority] = mapped_column(str_enum(Priority))
    first_response_minutes: Mapped[int] = mapped_column(Integer)
    resolution_minutes: Mapped[int] = mapped_column(Integer)


class InboundEvent(IdMixin, TimestampMixin, TenantScopedMixin, Base):
    """A message as received from a channel, stored before any processing.

    The ingest API writes this row and enqueues it; the worker turns it into a ticket message.
    Keeping it means nothing is lost if the queue is down (a sweeper re-enqueues stale rows).
    """

    __tablename__ = "inbound_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedup_key"),
        Index("ix_inbound_events_status_created", "status", "created_at"),
    )

    channel_id: Mapped[uuid.UUID] = _fk("channels", ondelete=None)
    dedup_key: Mapped[str] = mapped_column(String(64))
    # The normalized InboundMessage (app.channels.base) as JSON.
    payload: Mapped[JSONDict] = mapped_column(JSONB)
    status: Mapped[InboundStatus] = mapped_column(
        str_enum(InboundStatus), default=InboundStatus.received
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    ticket_id: Mapped[uuid.UUID | None] = _fk("tickets", nullable=True, ondelete="SET NULL")
    message_id: Mapped[uuid.UUID | None] = _fk("messages", nullable=True, ondelete="SET NULL")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
