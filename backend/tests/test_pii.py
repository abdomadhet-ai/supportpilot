import pytest

from app.pipeline.pii import redact


@pytest.mark.parametrize("text, kind", [
    ("mail me at ahmed.m+shop@example.com please", "EMAIL"),
    ("رقمي 01001234567 كلموني", "PHONE"),
    ("call +20 100 123 4567", "PHONE"),
    ("رقمي ٠١٠٠١٢٣٤٥٦٧", "PHONE"),                       # Arabic-Indic digits
    ("card 4111 1111 1111 1111 exp 12/28", "CARD"),
    ("card 4111-1111-1111-1111", "CARD"),
    ("الرقم القومي 29801011234567", "NATIONAL_ID"),
    ("IBAN EG38 0019 0005 0000 0000 2631 8000 2", "IBAN"),
])
def test_detects_and_masks(text, kind):
    r = redact(text)
    assert f"[{kind}_1]" in r.text, r.text
    original = r.mapping[f"[{kind}_1]"]
    assert original not in r.text
    assert r.counts == {kind: 1}


def test_keeps_order_ids_amounts_dates_and_short_numbers():
    text = "Order ORD-1001 cost 1450 EGP on 2026-12-01, item #12, code 123456"
    assert redact(text).text == text


def test_invalid_card_number_is_not_called_a_card():
    r = redact("ref 1234 5678 9012 3456")  # fails Luhn
    assert "[CARD_" not in r.text


def test_same_value_gets_same_placeholder_across_messages():
    mapping: dict[str, str] = {}
    a = redact("email a@example.com", mapping)
    b = redact("again a@example.com and b@example.com", mapping)
    assert a.text == "email [EMAIL_1]"
    assert b.text == "again [EMAIL_1] and [EMAIL_2]"
    assert b.counts == {"EMAIL": 2}


def test_mixed_arabic_message():
    text = "انا أحمد، ايميلي ahmed@example.com وموبايلي 0100 123 4567 والأوردر ORD-1001"
    r = redact(text)
    assert r.text == "انا أحمد، ايميلي [EMAIL_1] وموبايلي [PHONE_1] والأوردر ORD-1001"
