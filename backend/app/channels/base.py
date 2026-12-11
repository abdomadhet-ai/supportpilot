"""The one message shape every channel is converted into, and the adapter contract.

Adding a channel (e.g. WhatsApp) = write a ChannelAdapter that turns the provider's webhook
JSON into an InboundMessage, and register it in app/channels/registry.py.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, ClassVar, Protocol

from pydantic import BaseModel, Field, model_validator

from app.db.enums import ChannelType

Email = Annotated[str, Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class CustomerRef(BaseModel):
    """How the sender identifies themself. At least one identifier is required."""

    external_id: str | None = Field(default=None, max_length=128)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _needs_an_identifier(self) -> "CustomerRef":
        if not (self.external_id or self.email or self.phone):
            raise ValueError("customer needs at least one of external_id, email or phone")
        return self


class Attachment(BaseModel):
    filename: str = Field(max_length=300)
    content_type: str | None = Field(default=None, max_length=120)
    size_bytes: int | None = Field(default=None, ge=0)
    url: str | None = Field(default=None, max_length=2000)


class InboundMessage(BaseModel):
    channel_type: ChannelType
    # Provider's id for this message; used for de-duplication when present.
    external_message_id: str | None = Field(default=None, max_length=256)
    # Conversation id: email thread root, chat session id, or caller-supplied key.
    thread_key: str | None = Field(default=None, max_length=256)
    # Other message ids this one replies to (email In-Reply-To / References).
    related_message_ids: list[Annotated[str, Field(max_length=256)]] = Field(
        default_factory=list, max_length=50
    )
    customer: CustomerRef
    subject: str | None = Field(default=None, max_length=300)
    body: str = Field(min_length=1)
    attachments: list[Attachment] = Field(default_factory=list, max_length=20)
    received_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChannelAdapter(Protocol):
    channel_type: ClassVar[ChannelType]

    def parse(self, raw: dict[str, Any]) -> InboundMessage:
        """Validate the provider payload and convert it. Raises pydantic.ValidationError."""
        ...
