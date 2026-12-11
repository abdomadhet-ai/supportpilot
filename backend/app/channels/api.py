"""Generic API / webhook channel: the caller already sends our normalized shape."""

from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from app.channels.base import Attachment, CustomerRef, InboundMessage
from app.db.enums import ChannelType


class ApiPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: str | None = Field(default=None, max_length=256)
    thread_id: str | None = Field(default=None, max_length=256)
    customer: CustomerRef
    subject: str | None = Field(default=None, max_length=300)
    text: str = Field(min_length=1)
    attachments: list[Attachment] = Field(default_factory=list, max_length=20)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApiAdapter:
    channel_type: ClassVar[ChannelType] = ChannelType.api

    def parse(self, raw: dict[str, Any]) -> InboundMessage:
        p = ApiPayload.model_validate(raw)
        return InboundMessage(
            channel_type=self.channel_type,
            external_message_id=p.message_id,
            thread_key=p.thread_id,
            customer=p.customer,
            subject=p.subject,
            body=p.text,
            attachments=p.attachments,
            metadata=p.metadata,
        )
