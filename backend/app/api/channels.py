import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.channels.registry import ADAPTERS
from app.core import audit, ingest_keys
from app.core.deps import admin_only, supervisor_or_admin
from app.db.enums import ActorType, ChannelType
from app.db.models import Channel, User
from app.db.session import get_db

router = APIRouter(prefix="/channels", tags=["channels"])


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: ChannelType
    name: str
    is_active: bool
    has_ingest_key: bool = False
    rate_limit_per_minute: int | None = None

    @classmethod
    def of(cls, ch: Channel) -> "ChannelOut":
        out = cls.model_validate(ch)
        out.has_ingest_key = bool(ch.config.get(ingest_keys.CONFIG_FIELD))
        out.rate_limit_per_minute = ch.config.get("rate_limit_per_minute")
        return out


class ChannelCreate(BaseModel):
    type: ChannelType
    name: str = Field(min_length=1, max_length=120)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=10_000)


class ChannelWithKey(BaseModel):
    channel: ChannelOut
    ingest_key: str
    ingest_url: str
    note: str = "Store this key now; it is not shown again."


def _with_key(ch: Channel, key: str) -> ChannelWithKey:
    return ChannelWithKey(channel=ChannelOut.of(ch), ingest_key=key,
                          ingest_url=f"/api/v1/ingest/{ch.id}")


@router.get("", response_model=list[ChannelOut])
def list_channels(_: User = Depends(supervisor_or_admin), db: Session = Depends(get_db)):
    return [ChannelOut.of(c) for c in db.scalars(select(Channel).order_by(Channel.name))]


@router.post("", response_model=ChannelWithKey, status_code=status.HTTP_201_CREATED)
def create_channel(body: ChannelCreate, admin: User = Depends(admin_only),
                   db: Session = Depends(get_db)):
    if body.type not in ADAPTERS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Channel type '{body.type}' has no adapter yet")
    config = {}
    if body.rate_limit_per_minute:
        config["rate_limit_per_minute"] = body.rate_limit_per_minute
    ch = Channel(type=body.type, name=body.name, config=config)
    key = ingest_keys.new_key()
    ingest_keys.set_key(ch, key)
    db.add(ch)
    db.flush()
    audit.record(db, event="channel.created", entity_type="channel", entity_id=ch.id,
                 actor_type=ActorType.user, actor_user_id=admin.id,
                 payload={"type": ch.type.value, "name": ch.name})
    db.commit()
    return _with_key(ch, key)


@router.post("/{channel_id}/rotate-key", response_model=ChannelWithKey)
def rotate_key(channel_id: uuid.UUID, admin: User = Depends(admin_only),
               db: Session = Depends(get_db)):
    ch = db.scalar(select(Channel).where(Channel.id == channel_id))
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    key = ingest_keys.new_key()
    ingest_keys.set_key(ch, key)
    audit.record(db, event="channel.key_rotated", entity_type="channel", entity_id=ch.id,
                 actor_type=ActorType.user, actor_user_id=admin.id)
    db.commit()
    return _with_key(ch, key)
