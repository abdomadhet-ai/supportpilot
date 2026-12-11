from functools import lru_cache

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    cors_origins: list[str] = ["http://localhost:3000"]

    database_url: str = "postgresql+psycopg://supportpilot:supportpilot@db:5432/supportpilot"
    test_database_url: str = (
        "postgresql+psycopg://supportpilot:supportpilot@db:5432/supportpilot_test"
    )
    redis_url: str = "redis://redis:6379/0"

    jwt_secret: SecretStr = SecretStr(DEFAULT_JWT_SECRET)
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 480

    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    fake_llm_latency_ms: int = 0
    # Anyone who can reach the app may create a workspace. Turn off for a private install.
    allow_signup: bool = True  # LLM_PROVIDER=fake only: simulated API latency
    openai_api_key: SecretStr | None = None

    embedding_provider: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536

    max_message_chars: int = 20_000
    seed_password: SecretStr = SecretStr("Demo-Pass-2026")
    seed_ingest_key: SecretStr = SecretStr("spk_dev_demo_ingest_key")

    @model_validator(mode="after")
    def _refuse_default_secret_in_production(self) -> "Settings":
        if self.app_env == "production" and (
            self.jwt_secret.get_secret_value() == DEFAULT_JWT_SECRET
        ):
            raise ValueError("JWT_SECRET must be set to a real secret in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
