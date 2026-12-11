"""Website chat widget messages."""

from typing import Any, ClassVar

from pydantic import BaseModel, Field

from app.channels.base import CustomerRef, Email, InboundMessage
from app.db.enums import ChannelType


class Visitor(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=200)


class WebchatPayload(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    message_id: str | None = Field(default=None, max_length=256)
    visitor: Visitor
    text: str = Field(min_length=1)
    page_url: str | None = Field(default=None, max_length=2000)


class WebchatAdapter:
    channel_type: ClassVar[ChannelType] = ChannelType.webchat

    def parse(self, raw: dict[str, Any]) -> InboundMessage:
        p = WebchatPayload.model_validate(raw)
        return InboundMessage(
            channel_type=self.channel_type,
            external_message_id=p.message_id,
            thread_key=f"chat:{p.session_id}",
            customer=CustomerRef(
                external_id=p.visitor.id, email=p.visitor.email,
                phone=p.visitor.phone, name=p.visitor.name,
            ),
            body=p.text,
            metadata={"page_url": p.page_url} if p.page_url else {},
        )
