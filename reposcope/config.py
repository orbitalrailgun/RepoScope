from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    """Runtime configuration, loaded from environment variables / .env.

    Storage backend is pluggable per the project's architecture decision:
    sqlite by default, or any SQLAlchemy DSN (e.g. Postgres) via REPOSCOPE_DB_DSN.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    db_dsn: str = Field(default="sqlite:///./reposcope.db", alias="REPOSCOPE_DB_DSN")
    log_level: str = Field(default="INFO", alias="REPOSCOPE_LOG_LEVEL")
    cache_ttl_seconds: int = Field(default=21600, alias="REPOSCOPE_CACHE_TTL_SECONDS")  # 6h

    github_tokens: str = Field(default="", alias="GITHUB_TOKENS")
    gitlab_tokens: str = Field(default="", alias="GITLAB_TOKENS")
    gitlab_base_url: str = Field(default="https://gitlab.com", alias="GITLAB_BASE_URL")
    bitbucket_username: str = Field(default="", alias="BITBUCKET_USERNAME")
    bitbucket_app_passwords: str = Field(default="", alias="BITBUCKET_APP_PASSWORDS")

    llm_base_url: str = Field(default="http://localhost:11434/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="ollama", alias="LLM_API_KEY")
    llm_model: str = Field(default="llama3.1", alias="LLM_MODEL")
    ai_max_query_terms: int = Field(default=10, alias="REPOSCOPE_AI_MAX_QUERY_TERMS")
    ai_triage_max_retries: int = Field(default=5, alias="REPOSCOPE_AI_TRIAGE_MAX_RETRIES")
    # Not sending max_tokens at all does NOT mean "unlimited" - many OpenAI-compatible
    # gateways apply their own conservative default in that case (observed: still truncating
    # a "reasoning" model's single-verdict response). An explicit generous number actually
    # overrides that default; None still exists for providers that truly need it omitted.
    ai_triage_max_tokens: int | None = Field(default=128000, alias="REPOSCOPE_AI_TRIAGE_MAX_TOKENS")
    ai_max_triage_candidates: int = Field(default=100, alias="REPOSCOPE_AI_MAX_TRIAGE_CANDIDATES")

    @property
    def github_token_pool(self) -> list[str]:
        return _split_csv(self.github_tokens)

    @property
    def gitlab_token_pool(self) -> list[str]:
        return _split_csv(self.gitlab_tokens)

    @property
    def bitbucket_app_password_pool(self) -> list[str]:
        return _split_csv(self.bitbucket_app_passwords)


def get_settings() -> Settings:
    return Settings()
