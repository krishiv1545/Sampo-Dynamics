from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    twilio_account_sid: str | None = None
    twilio_auth_token: SecretStr | None = None
    public_base_url: AnyHttpUrl | None = None
    verify_twilio_signature: bool = True
    max_media_per_message: int = Field(default=10, ge=1, le=20)
    ingestion_queue_capacity: int = Field(default=20, ge=1, le=1_000)
    log_level: str = "INFO"
    qa_max_questions: int = Field(default=0, ge=0)
    qa_database: Path = Path("data/qa.sqlite3")
    ollama_url: AnyHttpUrl = "http://127.0.0.1:11434"
    qdrant_url: AnyHttpUrl = "http://127.0.0.1:6333"
    embedding_model: str = "nomic-embed-text"
    answer_model: str = "qwen3.8:27b"
    qa_demo_enabled: bool = False
    answer_backend: Literal["api", "local"] = "api"
    groq_api_key: SecretStr | None = None
    api_answer_model: str = "openai/gpt-oss-20b"
    ollama_answer_model: str = "qwen3:4b-instruct"

    def webhook_url(self, path: str) -> str | None:
        if self.public_base_url is None:
            return None
        return f"{str(self.public_base_url).rstrip('/')}{path}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
