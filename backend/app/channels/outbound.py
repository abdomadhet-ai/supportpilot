"""Delivering replies back to the customer's channel.

Each channel gets a sender. The MVP has a logging sender for every channel: the reply is
stored and audited as delivered, but no real email/chat message is sent. A real provider
(SMTP/SendGrid, the chat widget's push API, WhatsApp Cloud API) is a new sender class.
"""

import logging
from typing import Protocol

from app.db.enums import ChannelType
from app.db.models import Message, Ticket

log = logging.getLogger(__name__)


class ChannelSender(Protocol):
    def send(self, ticket: Ticket, message: Message) -> dict:
        """Deliver the message; return provider details (ids) to keep in the audit log."""
        ...


class LogSender:
    def __init__(self, channel_type: ChannelType) -> None:
        self.channel_type = channel_type

    def send(self, ticket: Ticket, message: Message) -> dict:
        log.info("[%s] reply for ticket %s (%d chars) - not sent: log-only sender",
                 self.channel_type.value, ticket.id, len(message.body))
        return {"provider": "log", "delivered": False}


SENDERS: dict[ChannelType, ChannelSender] = {t: LogSender(t) for t in ChannelType}


def get_sender(channel_type: ChannelType) -> ChannelSender:
    return SENDERS[channel_type]
