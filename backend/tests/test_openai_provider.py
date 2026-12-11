"""OpenAI provider with a stubbed client (no network, no key)."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from openai.lib._parsing._completions import type_to_response_format_param

from app.llm.base import LLMNotConfigured, LLMRefused
from app.llm.openai_provider import OpenAIProvider
from app.llm.pricing import cost_usd
from app.pipeline.classify import ClassificationOutput
from tests.conftest import classification


def _client(parsed=None, refusal=None, model="gpt-4o-mini-2024-07-18"):
    calls = []

    def parse(**kwargs):
        calls.append(kwargs)
        msg = SimpleNamespace(parsed=parsed, refusal=refusal)
        return SimpleNamespace(
            model=model, choices=[SimpleNamespace(message=msg)],
            usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=200),
        )

    client = SimpleNamespace(beta=SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(parse=parse))))
    return client, calls


def test_classification_schema_is_accepted_by_openai_strict_mode():
    # Raises if the Pydantic model cannot become a strict JSON schema.
    fmt = type_to_response_format_param(ClassificationOutput)
    assert fmt["json_schema"]["strict"] is True


def test_structured_call_returns_value_usage_and_cost():
    value = ClassificationOutput.model_validate(classification())
    client, calls = _client(parsed=value)
    p = OpenAIProvider(api_key="test", model="gpt-4o-mini", client=client)
    r = p.structured(system="sys", user="usr", schema=ClassificationOutput, name="classify")

    assert r.value is value
    assert r.usage.model == "gpt-4o-mini-2024-07-18"
    assert r.usage.cost_usd == Decimal("0.000270")  # 1000*0.15/1M + 200*0.60/1M
    assert calls[0]["response_format"] is ClassificationOutput
    assert calls[0]["temperature"] == 0
    assert [m["role"] for m in calls[0]["messages"]] == ["system", "user"]


def test_refusal_raises():
    client, _ = _client(refusal="I can't help with that")
    p = OpenAIProvider(api_key="test", model="gpt-4o-mini", client=client)
    with pytest.raises(LLMRefused):
        p.structured(system="s", user="u", schema=ClassificationOutput, name="classify")


def test_unknown_model_costs_zero():
    assert cost_usd("some-new-model", 1000, 1000) == Decimal("0")


def test_factory_requires_a_key(monkeypatch):
    from app.config import get_settings
    from app.llm import factory

    factory.get_llm.cache_clear()
    monkeypatch.setattr(get_settings(), "openai_api_key", None)
    with pytest.raises(LLMNotConfigured):
        factory.get_llm()
    factory.get_llm.cache_clear()


def test_draft_and_actions_schemas_are_accepted_by_openai_strict_mode():
    from app.pipeline.actions import ActionsOutput
    from app.pipeline.draft import DraftOutput

    for schema in (DraftOutput, ActionsOutput):
        assert type_to_response_format_param(schema)["json_schema"]["strict"] is True
    # The union of calls becomes anyOf (strict mode rejects oneOf).
    s = type_to_response_format_param(ActionsOutput)["json_schema"]["schema"]
    assert "anyOf" in s["properties"]["calls"]["items"]


def test_simulated_llm_outputs_match_the_real_schemas(monkeypatch):
    from app.config import get_settings
    from app.llm import factory
    from app.llm.prompts import classify_user_prompt
    from app.pipeline.actions import ActionsOutput
    from app.pipeline.classify import ClassificationOutput
    from app.pipeline.draft import DraftOutput

    factory.get_llm.cache_clear()
    monkeypatch.setattr(get_settings(), "llm_provider", "fake")
    llm = factory.get_llm()
    factory.get_llm.cache_clear()
    user = classify_user_prompt([("customer", "فين الأوردر ORD-1001؟")], {"tier": "standard"})
    c = llm.structured(system="", user=user, schema=ClassificationOutput, name="classify").value
    assert c.category.value == "shipping" and c.language == "ar"
    a = llm.structured(system="", user=user, schema=ActionsOutput, name="actions").value
    assert a.calls[0].order_id == "ORD-1001"
    d = llm.structured(system="", user='<source id="S1">x</source>', schema=DraftOutput,
                       name="draft").value
    assert d.cited_sources == ["S1"] and llm.calls == []  # no prompt history kept
