import time

import openai
from openai import OpenAI

from app.llm.base import LLMError, LLMRefused, LLMUsage, StructuredResult, T
from app.llm.pricing import cost_usd


class OpenAIProvider:
    """OpenAI Chat Completions with Structured Outputs (strict JSON schema from Pydantic)."""

    def __init__(self, api_key: str, model: str, *, timeout: float = 30.0,
                 max_retries: int = 2, client: OpenAI | None = None) -> None:
        self.model = model
        self.client = client or OpenAI(api_key=api_key, timeout=timeout, max_retries=max_retries)

    def structured(self, *, system: str, user: str, schema: type[T],
                   name: str) -> StructuredResult[T]:
        started = time.perf_counter()
        try:
            completion = self.client.beta.chat.completions.parse(
                model=self.model,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
                response_format=schema,
                temperature=0,
            )
        except openai.LengthFinishReasonError as e:
            raise LLMError(f"{name}: response was cut off") from e
        except openai.APIError as e:
            raise LLMError(f"{name}: OpenAI API error: {type(e).__name__}") from e

        latency_ms = int((time.perf_counter() - started) * 1000)
        choice = completion.choices[0].message
        if choice.refusal:
            raise LLMRefused(f"{name}: model refused")
        if choice.parsed is None:
            raise LLMError(f"{name}: no structured output returned")

        u = completion.usage
        prompt = u.prompt_tokens if u else 0
        output = u.completion_tokens if u else 0
        usage = LLMUsage(
            model=completion.model or self.model,
            prompt_tokens=prompt,
            completion_tokens=output,
            cost_usd=cost_usd(completion.model or self.model, prompt, output),
            latency_ms=latency_ms,
        )
        return StructuredResult(value=choice.parsed, usage=usage)
