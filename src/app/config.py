from functools import lru_cache

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    twilio_auth_token: SecretStr | None = None
    public_base_url: AnyHttpUrl | None = None
    verify_twilio_signature: bool = True
    max_media_per_message: int = Field(default=10, ge=1, le=20)
    ingestion_queue_capacity: int = Field(default=20, ge=1, le=1_000)
    log_level: str = "INFO"

    def webhook_url(self, path: str) -> str | None:
        if self.public_base_url is None:
            return None
        return f"{str(self.public_base_url).rstrip('/')}{path}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
