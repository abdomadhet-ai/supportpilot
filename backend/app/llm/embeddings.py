"""Embedding providers. Pipeline and KB code depend on EmbeddingProvider only."""

import hashlib
import math
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from app.config import get_settings
from app.db.models import EMBEDDING_DIM
from app.llm.base import LLMError, LLMNotConfigured, LLMUsage
from app.llm.pricing import cost_usd

BATCH = 96


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    usage: LLMUsage


class EmbeddingProvider(Protocol):
    model: str
    dim: int

    def embed(self, texts: list[str]) -> EmbeddingResult: ...


class OpenAIEmbeddingProvider:
    def __init__(self, api_key: str, model: str, dim: int, client=None) -> None:
        from openai import OpenAI

        self.model, self.dim = model, dim
        self.client = client or OpenAI(api_key=api_key, timeout=30.0, max_retries=2)

    def embed(self, texts: list[str]) -> EmbeddingResult:
        import openai

        started = time.perf_counter()
        vectors: list[list[float]] = []
        tokens = 0
        for i in range(0, len(texts), BATCH):
            batch = [t[:8000] or " " for t in texts[i:i + BATCH]]
            try:
                resp = self.client.embeddings.create(model=self.model, input=batch,
                                                     dimensions=self.dim)
            except openai.APIError as e:
                raise LLMError(f"embeddings: OpenAI API error: {type(e).__name__}") from e
            vectors.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
            tokens += resp.usage.prompt_tokens if resp.usage else 0
        return EmbeddingResult(vectors, LLMUsage(
            model=self.model, prompt_tokens=tokens, cost_usd=cost_usd(self.model, tokens, 0),
            latency_ms=int((time.perf_counter() - started) * 1000)))


_WORD = re.compile(r"\w+", re.UNICODE)


class FakeEmbeddingProvider:
    """Hashed bag of words: texts sharing words are close. For tests and offline use."""

    model = "fake-embedding"

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def vector(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for w in _WORD.findall(text.lower()):
            h = int.from_bytes(hashlib.md5(w.encode()).digest()[:4], "big")
            v[h % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed(self, texts: list[str]) -> EmbeddingResult:
        return EmbeddingResult([self.vector(t) for t in texts], LLMUsage(model=self.model))


@lru_cache
def get_embedder() -> EmbeddingProvider:
    s = get_settings()
    if s.embedding_dim != EMBEDDING_DIM:
        raise LLMNotConfigured(
            f"EMBEDDING_DIM={s.embedding_dim} but the database column is vector({EMBEDDING_DIM}); "
            "a migration and a full re-index are needed to change it")
    if s.embedding_provider == "openai":
        key = s.openai_api_key.get_secret_value() if s.openai_api_key else ""
        if not key:
            raise LLMNotConfigured("OPENAI_API_KEY is not set in .env")
        return OpenAIEmbeddingProvider(key, s.embedding_model, s.embedding_dim)
    if s.embedding_provider == "fake":
        return FakeEmbeddingProvider()
    raise LLMNotConfigured(f"Unknown EMBEDDING_PROVIDER '{s.embedding_provider}'")
