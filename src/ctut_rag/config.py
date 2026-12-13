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
    # - gemini_model: gemini-2.5-flash / 2.5-flash-lite trả 404 với key mới, còn
    #   gemini-flash-latest dễ cao tải 503 → mặc định gemini-3.5-flash-lite (đã kiểm chứng
    #   ổn định ở Tasks 8–13 với 0 lỗi API và cho kết quả eval tái lập được)
    gemini_model: str = "gemini-3.5-flash-lite"
    qdrant_url: str = "data/index/qdrant"
    index_dir: Path = Path("data/index")
    embed_model: str = "intfloat/multilingual-e5-small"
    rerank_model: str | None = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    llm_backend: Literal["gemini", "ollama"] = "gemini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    # Hiệu chuẩn trên tập dev (Task 9): k=15 đạt ~1.83s/câu CPU; min_score=0.05 (FP=8.0%)
    rerank_candidates: int = Field(default=15, ge=1)
    min_score: float = Field(default=0.05, ge=0.0, le=1.0, allow_inf_nan=False)
    torch_threads: int = Field(default=4, ge=1)
    log_consent: bool = False
    trust_proxy: bool = False
    admin_token: str | None = None
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated allowed CORS origins into a deduplicated list."""
        seen: set[str] = set()
        origins: list[str] = []
        for token in self.cors_origins.split(","):
            cleaned = token.strip().rstrip("/")
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                origins.append(cleaned)
        return origins

    @field_validator("gemini_api_key", "admin_token", mode="before")
    @classmethod
    def _blank_str_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("rerank_model", mode="before")
    @classmethod
    def _normalize_rerank_model(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned or cleaned.lower() == "none":
                return None
            return cleaned
        return value
