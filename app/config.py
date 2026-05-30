from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    bot_token: str = Field(alias="BOT_TOKEN")
    database_url: str = Field(alias="DATABASE_URL")
    agent_api_key: str | None = Field(default=None, alias="AGENT_API_KEY")
    agent_base_url: str | None = Field(default=None, alias="AGENT_BASE_URL")
    agent_model: str | None = Field(default=None, alias="AGENT_MODEL")

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
