"""Fixed rules: keyword sensitivity, escalation decisions, priority."""

from types import SimpleNamespace

import pytest

from app.core.tenant_settings import TenantSettings
from app.db.enums import CustomerTier, Priority
from app.pipeline.classify import ClassificationOutput
from app.pipeline.priority import decide_priority
from app.pipeline.sensitivity import evaluate, keyword_reasons
from tests.conftest import classification


@pytest.mark.parametrize("text, reason", [
    ("If I don't get my money I will call my lawyer", "legal_threat"),
    ("I'll take you to court", "legal_threat"),
    ("هشتكيكم لجهاز حماية المستهلك", "legal_threat"),
    ("هرفع عليكم قضيه", "legal_threat"),                 # taa marbuta written as haa
    ("والمحامي بتاعي هيكلمكم", "legal_threat"),           # attached prefix و
    ("I want to end my life", "safety_risk"),
    ("انا هموت نفسي", "safety_risk"),
    ("حد دخل على حسابي وطلب حاجات", "fraud_or_account_takeover"),
    ("my account was hacked", "fraud_or_account_takeover"),
    ("Can I talk to a human please?", "wants_human"),
    ("عايز اكلم حد بني ادم مش بوت", "wants_human"),
    ("عايز أكلم حد", "wants_human"),                     # hamza on alef normalized
])
def test_keyword_rules_find(text, reason):
    assert reason in keyword_reasons(text)


@pytest.mark.parametrize("text", [
    "I have an issue with my order",          # 'sue' inside 'issue'
    "The courtyard delivery was fine",
    "فين الأوردر بتاعي؟",
    "Please resend my invoice",
])
def test_keyword_rules_do_not_fire_on_normal_text(text):
    assert keyword_reasons(text) == set()


def _ctx(tier=CustomerTier.standard, inbound=1, **settings):
    return SimpleNamespace(settings=TenantSettings(**settings),
                           customer=SimpleNamespace(tier=tier),
                           data={"inbound_message_count": inbound})


def _out(**kw) -> ClassificationOutput:
    return ClassificationOutput.model_validate(classification(**kw))


def test_normal_message_is_not_escalated():
    assert evaluate(_ctx(), _out(), "where is my order", 0) == {}


def test_model_flag_and_keyword_are_both_recorded():
    reasons = evaluate(_ctx(), _out(flags={"legal_threat": True}), "my lawyer will call", 0)
    assert reasons == {"legal_threat": "both"}
    assert evaluate(_ctx(), _out(flags={"wants_human": True}), "hmm", 0) == {
        "wants_human": "model"}


def test_refund_over_limit():
    assert "refund_over_limit" in evaluate(_ctx(), _out(refund_amount=501), "", 0)
    assert "refund_over_limit" not in evaluate(_ctx(), _out(refund_amount=500), "", 0)
    assert "refund_over_limit" in evaluate(_ctx(refund_escalation_amount=100),
                                           _out(refund_amount=150), "", 0)


def test_very_negative_escalates_only_for_configured_tiers():
    angry = _out(sentiment="very_negative")
    assert "vip_negative" in evaluate(_ctx(CustomerTier.vip), angry, "", 0)
    assert "vip_negative" in evaluate(_ctx(CustomerTier.premium), angry, "", 0)
    assert "vip_negative" not in evaluate(_ctx(CustomerTier.standard), angry, "", 0)


def test_repeat_contact_by_messages_or_similar_tickets():
    assert "repeat_contact" in evaluate(_ctx(inbound=3), _out(), "", 0)
    assert "repeat_contact" not in evaluate(_ctx(inbound=2), _out(), "", 0)
    assert "repeat_contact" in evaluate(_ctx(), _out(), "", similar_recent_tickets=2)


def test_low_confidence():
    assert "low_confidence" in evaluate(_ctx(), _out(confidence=0.4), "", 0)
    assert "low_confidence" not in evaluate(_ctx(escalation_min_confidence=0.3),
                                            _out(confidence=0.4), "", 0)


@pytest.mark.parametrize("model, tier, sentiment, reasons, expected", [
    ("low", "standard", "neutral", {}, "low"),
    ("medium", "vip", "neutral", {}, "high"),
    ("medium", "standard", "very_negative", {}, "high"),
    ("high", "vip", "very_negative", {}, "urgent"),
    ("low", "standard", "neutral", {"legal_threat": "rule"}, "urgent"),
    ("low", "standard", "neutral", {"wants_human": "model"}, "low"),
    ("medium", "standard", "neutral", {"repeat_contact": "rule"}, "high"),
    ("urgent", "vip", "very_negative", {}, "urgent"),
])
def test_decide_priority(model, tier, sentiment, reasons, expected):
    out = _out(suggested_priority=model, sentiment=sentiment)
    priority, why = decide_priority(out, CustomerTier(tier), reasons)
    assert priority == Priority(expected)
    assert why[0].startswith(f"model: {model}")
