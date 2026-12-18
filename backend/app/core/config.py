from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    cors_origin_regex: str = ""

    database_url: str = "sqlite+aiosqlite:///./incidentmind.db"

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    groq_fast_model: str = "openai/gpt-oss-20b"
    groq_fallback_model: str = ""

    hindsight_base_url: str = "http://localhost:8888"
    hindsight_api_key: str = ""
    hindsight_bank_id: str = "incidentmind-org"

    band_rest_url: str = "https://app.band.ai"
    band_ws_url: str = "wss://app.band.ai/api/v1/socket/websocket"
    band_commander_agent_id: str = ""
    band_commander_api_key: str = ""
    band_memory_agent_id: str = ""
    band_memory_api_key: str = ""
    band_analyst_agent_id: str = ""
    band_analyst_api_key: str = ""
    band_critic_agent_id: str = ""
    band_critic_api_key: str = ""
    band_reporter_agent_id: str = ""
    band_reporter_api_key: str = ""

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def band_configured(self) -> bool:
        pairs = [
            (self.band_commander_agent_id, self.band_commander_api_key),
            (self.band_memory_agent_id, self.band_memory_api_key),
            (self.band_analyst_agent_id, self.band_analyst_api_key),
            (self.band_critic_agent_id, self.band_critic_api_key),
            (self.band_reporter_agent_id, self.band_reporter_api_key),
        ]
        return all(bool(agent_id and api_key) for agent_id, api_key in pairs)

    @property
    def band_two_agent_configured(self) -> bool:
        return bool(
            self.band_commander_agent_id
            and self.band_commander_api_key
            and self.band_memory_agent_id
            and self.band_memory_api_key
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
