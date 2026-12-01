from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.0-flash"
    qdrant_url: str = "data/index/qdrant"
    index_dir: Path = Path("data/index")
    embed_model: str = "BAAI/bge-m3"
    llm_backend: Literal["gemini", "ollama"] = "gemini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    rerank_candidates: int = 30
    min_score: float = 0.35
    log_consent: bool = False
    admin_token: str | None = None
