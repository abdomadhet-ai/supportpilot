"""Sending a reply on a ticket: shared by the auto-send step and by agents."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.channels.outbound import get_sender
from app.core import audit
from app.db.enums import ActorType, MessageDirection, ReplyStatus, TicketStatus
from app.db.models import Message, SuggestedReply, Ticket


def send_reply(db: Session, ticket: Ticket, body: str, *, actor_type: ActorType,
               actor_user_id: uuid.UUID | None = None,
               suggestion: SuggestedReply | None = None) -> Message:
    now = datetime.now(UTC)
    msg = Message(ticket_id=ticket.id, direction=MessageDirection.outbound,
                  author_type=actor_type, author_user_id=actor_user_id, body=body)
    db.add(msg)
    db.flush()
    if suggestion is not None:
        suggestion.status = ReplyStatus.sent
        suggestion.final_body = body
        if body.strip() != suggestion.body.strip():
            suggestion.edited_by_user_id = actor_user_id
    if ticket.first_response_at is None:
        ticket.first_response_at = now
    if ticket.status not in (TicketStatus.escalated, TicketStatus.pending_approval):
        ticket.status = TicketStatus.pending_customer
    ticket.updated_at = now

    delivery = get_sender(ticket.channel.type).send(ticket, msg)
    audit.record(db, event="reply.sent", entity_type="message", entity_id=msg.id,
                 ticket_id=ticket.id, actor_type=actor_type, actor_user_id=actor_user_id,
                 payload={"suggested_reply_id": str(suggestion.id) if suggestion else None,
                          "edited": bool(suggestion and suggestion.edited_by_user_id),
                          "delivery": delivery})
    return msg
