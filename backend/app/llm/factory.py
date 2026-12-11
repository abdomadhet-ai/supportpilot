from functools import lru_cache

from app.config import get_settings
from app.llm.base import LLMNotConfigured, LLMProvider


@lru_cache
def get_llm() -> LLMProvider:
    s = get_settings()
    if s.llm_provider == "openai":
        key = s.openai_api_key.get_secret_value() if s.openai_api_key else ""
        if not key:
            raise LLMNotConfigured("OPENAI_API_KEY is not set in .env")
        from app.llm.openai_provider import OpenAIProvider

        return OpenAIProvider(api_key=key, model=s.llm_model)
    if s.llm_provider == "fake":
        from app.llm.fake import simulated_llm

        return simulated_llm(s.fake_llm_latency_ms)
    raise LLMNotConfigured(f"Unknown LLM_PROVIDER '{s.llm_provider}'")
