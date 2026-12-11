"""Inbound email, as JSON posted by an inbound-mail webhook (SendGrid/Mailgun/Postmark style)."""

from html.parser import HTMLParser
from typing import Any, ClassVar

from pydantic import BaseModel, Field, field_validator, model_validator

from app.channels.base import Attachment, CustomerRef, Email, InboundMessage
from app.db.enums import ChannelType


class EmailPayload(BaseModel):
    message_id: str = Field(min_length=1, max_length=256)
    from_email: Email
    from_name: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=300)
    text: str | None = None
    html: str | None = None
    in_reply_to: str | None = Field(default=None, max_length=256)
    # Either a list or the raw space-separated header.
    references: list[str] = Field(default_factory=list, max_length=50)
    attachments: list[Attachment] = Field(default_factory=list, max_length=20)

    @field_validator("references", mode="before")
    @classmethod
    def _split_header(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.split()
        return v or []

    @model_validator(mode="after")
    def _needs_body(self) -> "EmailPayload":
        if not ((self.text and self.text.strip()) or (self.html and self.html.strip())):
            raise ValueError("email has no text or html body")
        return self


class _TextExtractor(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return "".join(parser.parts)


class EmailAdapter:
    channel_type: ClassVar[ChannelType] = ChannelType.email

    def parse(self, raw: dict[str, Any]) -> InboundMessage:
        p = EmailPayload.model_validate(raw)
        related = [*p.references, *([p.in_reply_to] if p.in_reply_to else [])]
        # The first id in References is the thread root; fall back to the parent, then itself.
        thread_key = (p.references[0] if p.references else None) or p.in_reply_to or p.message_id
        return InboundMessage(
            channel_type=self.channel_type,
            external_message_id=p.message_id,
            thread_key=thread_key,
            related_message_ids=list(dict.fromkeys(related)),
            customer=CustomerRef(email=p.from_email, name=p.from_name),
            subject=p.subject,
            body=p.text if p.text and p.text.strip() else html_to_text(p.html or ""),
            attachments=p.attachments,
        )
