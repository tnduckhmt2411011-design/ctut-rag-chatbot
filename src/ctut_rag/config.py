from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    gemini_api_key: str | None = None
    # Tên model và tham số đã kiểm chứng / ghi chú từ Task 5 & 6:
    # - embed_model: kiểm chứng trên dev ở Task 5 (e5-small đạt Recall@5 76.7%, 8.03 c/s)
    # - gemini_model: gemini-2.5-flash trả 404 với tài khoản mới → mặc định gemini-flash-latest
    #   (alias động; khi chạy eval Task 8/15/17 nên pin model cụ thể, ví dụ gemini-3-flash-preview,
    #   để cache key và báo cáo tái lập được)
    gemini_model: str = "gemini-flash-latest"
    qdrant_url: str = "data/index/qdrant"
    index_dir: Path = Path("data/index")
    embed_model: str = "intfloat/multilingual-e5-small"
    llm_backend: Literal["gemini", "ollama"] = "gemini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    rerank_candidates: int = Field(default=30, ge=1)
    min_score: float = Field(default=0.35, ge=0.0, le=1.0, allow_inf_nan=False)
    log_consent: bool = False
    admin_token: str | None = None

    @field_validator("gemini_api_key", "admin_token", mode="before")
    @classmethod
    def _blank_str_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value
