from app.channels.api import ApiAdapter
from app.channels.base import ChannelAdapter
from app.channels.email import EmailAdapter
from app.channels.webchat import WebchatAdapter
from app.db.enums import ChannelType

# WhatsApp / Messenger: add an adapter class and one line here.
ADAPTERS: dict[ChannelType, ChannelAdapter] = {
    a.channel_type: a for a in (EmailAdapter(), WebchatAdapter(), ApiAdapter())
}


def get_adapter(channel_type: ChannelType) -> ChannelAdapter | None:
    return ADAPTERS.get(channel_type)
