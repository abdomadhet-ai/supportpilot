import pytest
from pydantic import ValidationError

from app.channels.api import ApiAdapter
from app.channels.email import EmailAdapter
from app.channels.webchat import WebchatAdapter
from app.db.enums import ChannelType
from app.pipeline.normalize import clean_body, normalize_phone, normalize_subject


def test_email_new_thread_uses_own_message_id():
    m = EmailAdapter().parse({
        "message_id": "<a1@mail>", "from_email": "Ahmed@Example.com", "from_name": "Ahmed",
        "subject": "Order late", "text": "Where is my order?",
    })
    assert m.channel_type == ChannelType.email
    assert m.thread_key == "<a1@mail>"
    assert m.related_message_ids == []
    assert m.customer.email == "Ahmed@Example.com"


def test_email_reply_threads_on_root_reference():
    m = EmailAdapter().parse({
        "message_id": "<a3@mail>", "from_email": "a@example.com", "text": "any update?",
        "in_reply_to": "<a2@mail>", "references": "<a1@mail> <a2@mail>",
    })
    assert m.thread_key == "<a1@mail>"
    assert m.related_message_ids == ["<a1@mail>", "<a2@mail>"]


def test_email_html_only_body_is_converted_to_text():
    m = EmailAdapter().parse({
        "message_id": "<h@mail>", "from_email": "a@example.com",
        "html": "<p>Hello</p><style>p{}</style><div>عايز <b>فاتورة</b></div>",
    })
    assert "Hello" in m.body and "عايز فاتورة" in m.body and "p{}" not in m.body


@pytest.mark.parametrize("payload", [
    {"message_id": "<x@mail>", "from_email": "a@example.com"},                    # no body
    {"message_id": "<x@mail>", "from_email": "not-an-email", "text": "hi"},
    {"from_email": "a@example.com", "text": "hi"},                                # no id
])
def test_email_invalid_payloads(payload):
    with pytest.raises(ValidationError):
        EmailAdapter().parse(payload)


def test_webchat_session_becomes_thread():
    m = WebchatAdapter().parse({
        "session_id": "s-9", "visitor": {"id": "C-001", "name": "Ahmed"},
        "text": "فين الأوردر؟", "page_url": "https://shop.example/cart",
    })
    assert m.thread_key == "chat:s-9"
    assert m.customer.external_id == "C-001"
    assert m.metadata["page_url"].endswith("/cart")


def test_webchat_needs_a_customer_identifier():
    with pytest.raises(ValidationError):
        WebchatAdapter().parse({"session_id": "s", "visitor": {"name": "anon"}, "text": "hi"})


def test_api_adapter_rejects_unknown_fields():
    ok = ApiAdapter().parse({"customer": {"email": "a@example.com"}, "text": "hi",
                             "thread_id": "t1"})
    assert ok.thread_key == "t1"
    with pytest.raises(ValidationError):
        ApiAdapter().parse({"customer": {"email": "a@example.com"}, "text": "hi", "x": 1})


def test_clean_body_strips_english_and_arabic_quotes():
    en = "Thanks, still waiting.\n\nOn Tue, 10 Dec 2026, Support <s@x.com> wrote:\n> old text"
    assert clean_body(en, strip_quotes=True) == "Thanks, still waiting."
    ar = "لسه مستني\r\n\r\n\r\nفي الثلاثاء 10 ديسمبر، الدعم كتب:\n> كلام قديم"
    assert clean_body(ar, strip_quotes=True) == "لسه مستني"


def test_clean_body_keeps_quote_only_message_and_removes_zero_width():
    assert clean_body("> only quoted", strip_quotes=True) == "> only quoted"
    assert clean_body("he​llo\n\n\n\nworld", strip_quotes=False) == "hello\n\nworld"


def test_normalize_subject_and_phone():
    assert normalize_subject("Re: FWD:  Order   Late") == "order late"
    assert normalize_subject("رد: الطلب متأخر") == "الطلب متأخر"
    assert normalize_phone("+20 100-123 4567") == "+201001234567"
    assert normalize_phone("  ") is None
