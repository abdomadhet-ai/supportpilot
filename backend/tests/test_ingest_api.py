from sqlalchemy import select

from app.db.enums import ChannelType, InboundStatus
from app.db.models import AuditLog, InboundEvent
from tests.conftest import auth_headers, make_channel

CHAT = {"session_id": "s1", "visitor": {"email": "a@example.com"}, "text": "hello"}


def post(client, channel_id, key, payload):
    return client.post(f"/api/v1/ingest/{channel_id}", json=payload,
                       headers={"X-Ingest-Key": key} if key else {})


def test_valid_message_is_stored_and_enqueued_not_processed(client, db, two_tenants, limiter,
                                                            enqueued):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat)
    r = post(client, ch.id, key, CHAT)
    assert r.status_code == 202, r.text
    assert r.json()["duplicate"] is False

    event = db.scalar(select(InboundEvent))
    assert event.tenant_id == acme.id
    assert event.status == InboundStatus.received
    assert event.payload["thread_key"] == "chat:s1"
    assert [str(e) for e in enqueued] == [r.json()["event_id"]]


def test_missing_or_wrong_key_or_unknown_channel_is_401(client, db, two_tenants, limiter,
                                                       enqueued):
    (acme, _), (globex, _) = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat)
    _, globex_key = make_channel(db, globex, ChannelType.webchat)
    assert post(client, ch.id, None, CHAT).status_code == 401
    assert post(client, ch.id, "spk_wrong", CHAT).status_code == 401
    assert post(client, ch.id, globex_key, CHAT).status_code == 401  # other tenant's key
    assert post(client, "00000000-0000-0000-0000-000000000000", key, CHAT).status_code == 401
    assert enqueued == []


def test_inactive_channel_rejected(client, db, two_tenants, limiter, enqueued):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat)
    ch.is_active = False
    db.commit()
    assert post(client, ch.id, key, CHAT).status_code == 401


def test_bad_payload_and_too_long_body_are_422(client, db, two_tenants, limiter, enqueued,
                                               monkeypatch):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat)
    r = post(client, ch.id, key, {"session_id": "s1", "text": "no visitor"})
    assert r.status_code == 422
    assert "input" not in r.json()["detail"][0]  # payload is not echoed back

    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "max_message_chars", 10)
    assert post(client, ch.id, key, {**CHAT, "text": "x" * 11}).status_code == 422
    assert enqueued == []


def test_oversized_request_is_413(client, db, two_tenants, limiter, enqueued):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat)
    r = post(client, ch.id, key, {**CHAT, "text": "x" * 600_000})
    assert r.status_code == 413


def test_same_provider_message_id_is_deduplicated(client, db, two_tenants, limiter, enqueued):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.email)
    mail = {"message_id": "<m1@mail>", "from_email": "a@example.com", "text": "hi"}
    first = post(client, ch.id, key, mail).json()
    second = post(client, ch.id, key, {**mail, "text": "retry with other text"}).json()
    assert second == {"event_id": first["event_id"], "duplicate": True}
    assert len(enqueued) == 1


def test_identical_text_without_id_is_deduplicated_but_new_text_is_not(client, db, two_tenants,
                                                                     limiter, enqueued):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat)
    assert post(client, ch.id, key, CHAT).json()["duplicate"] is False
    assert post(client, ch.id, key, CHAT).json()["duplicate"] is True
    assert post(client, ch.id, key, {**CHAT, "text": "another"}).json()["duplicate"] is False
    assert len(enqueued) == 2


def test_channel_rate_limit(client, db, two_tenants, limiter, enqueued):
    (acme, _), _ = two_tenants
    ch, key = make_channel(db, acme, ChannelType.webchat, rate_limit_per_minute=2)
    codes = [post(client, ch.id, key, {**CHAT, "text": f"m{i}"}).status_code for i in range(3)]
    assert codes == [202, 202, 429]


def test_admin_creates_channel_and_gets_working_key_once(client, db, two_tenants, limiter,
                                                        enqueued):
    headers = auth_headers(client, "acme", "admin@acme.test")
    r = client.post("/api/v1/channels", headers=headers,
                    json={"type": "api", "name": "CRM webhook"})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["channel"]["has_ingest_key"] is True
    payload = {"customer": {"email": "a@example.com"}, "text": "from crm"}
    assert post(client, created["channel"]["id"], created["ingest_key"], payload).status_code \
        == 202

    listed = client.get("/api/v1/channels", headers=headers).json()
    assert "ingest_key" not in listed[0] and "config" not in listed[0]

    rotated = client.post(f"/api/v1/channels/{created['channel']['id']}/rotate-key",
                          headers=headers).json()
    assert post(client, created["channel"]["id"], created["ingest_key"],
                {**payload, "text": "old key"}).status_code == 401
    assert post(client, created["channel"]["id"], rotated["ingest_key"],
                {**payload, "text": "new key"}).status_code == 202
    events = db.scalars(select(AuditLog.event).where(AuditLog.entity_type == "channel")).all()
    assert set(events) == {"channel.created", "channel.key_rotated"}


def test_agent_cannot_manage_channels(client, two_tenants):
    headers = auth_headers(client, "acme", "agent@acme.test")
    assert client.get("/api/v1/channels", headers=headers).status_code == 403
    assert client.post("/api/v1/channels", headers=headers,
                       json={"type": "api", "name": "x"}).status_code == 403


def test_channel_type_without_adapter_cannot_be_created(client, two_tenants):
    headers = auth_headers(client, "acme", "admin@acme.test")
    r = client.post("/api/v1/channels", headers=headers,
                    json={"type": "whatsapp", "name": "WA"})
    assert r.status_code == 422
