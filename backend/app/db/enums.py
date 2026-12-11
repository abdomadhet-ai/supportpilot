from enum import StrEnum


class Role(StrEnum):
    admin = "admin"
    supervisor = "supervisor"
    agent = "agent"


class CustomerTier(StrEnum):
    standard = "standard"
    premium = "premium"
    vip = "vip"


class ChannelType(StrEnum):
    email = "email"
    webchat = "webchat"
    api = "api"
    whatsapp = "whatsapp"
    messenger = "messenger"


class TicketStatus(StrEnum):
    new = "new"
    open = "open"
    pending_customer = "pending_customer"
    pending_approval = "pending_approval"
    escalated = "escalated"
    resolved = "resolved"
    closed = "closed"


class Priority(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class Category(StrEnum):
    billing = "billing"
    technical = "technical"
    shipping = "shipping"
    account_access = "account_access"
    refund = "refund"
    complaint = "complaint"
    general = "general"


class Sentiment(StrEnum):
    very_negative = "very_negative"
    negative = "negative"
    neutral = "neutral"
    positive = "positive"


class MessageDirection(StrEnum):
    inbound = "inbound"
    outbound = "outbound"
    internal_note = "internal_note"


class ActorType(StrEnum):
    customer = "customer"
    user = "user"
    ai = "ai"
    system = "system"


class ReplyStatus(StrEnum):
    draft = "draft"
    approved = "approved"
    sent = "sent"
    discarded = "discarded"


class ActionStatus(StrEnum):
    proposed = "proposed"
    pending_approval = "pending_approval"
    approved = "approved"
    rejected = "rejected"
    executed = "executed"
    failed = "failed"
    forbidden = "forbidden"


class PolicyMode(StrEnum):
    auto = "auto"
    approval = "approval"
    forbidden = "forbidden"


class KBSourceType(StrEnum):
    upload = "upload"
    faq = "faq"
    url = "url"


class KBDocStatus(StrEnum):
    pending = "pending"
    indexed = "indexed"
    failed = "failed"


class InboundStatus(StrEnum):
    received = "received"
    processed = "processed"
    duplicate = "duplicate"
    failed = "failed"
