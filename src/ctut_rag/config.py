import re
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_HF_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_HF_PREFIX_SEG_RE = re.compile(r"^[A-Za-z0-9._-]+$")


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
    gemini_temperature: float | None = Field(
        default=0.0, ge=0.0, le=2.0, allow_inf_nan=False
    )
    qdrant_url: str = "data/index/qdrant"
    index_dir: Path = Path("data/index")
    embed_model: str = "intfloat/multilingual-e5-small"
    rerank_model: str | None = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    llm_backend: Literal["gemini", "ollama", "openai_compat"] = "gemini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    openai_compat_url: str | None = None
    openai_compat_api_key: str | None = None
    openai_compat_model: str = "qwen4-35b-a3b-ud-iq4_xs"
    openai_compat_temperature: float | None = Field(
        default=0.2, ge=0.0, le=2.0, allow_inf_nan=False
    )
    openai_compat_max_tokens: int | None = Field(default=1536, ge=1)
    openai_compat_timeout: float = Field(default=95.0, gt=0.0, allow_inf_nan=False)
    # Hiệu chuẩn trên tập dev (Task 9): k=15 đạt ~1.83s/câu CPU; min_score=0.05 (FP=8.0%)
    rerank_candidates: int = Field(default=15, ge=1)
    min_score: float = Field(default=0.05, ge=0.0, le=1.0, allow_inf_nan=False)
    torch_threads: int = Field(default=4, ge=1)
    log_consent: bool = False
    trust_proxy: bool = False
    trusted_proxy_hops: int = Field(default=0, ge=0)
    rate_limit_rpm: int = Field(default=20, ge=1)
    daily_chat_limit: int = Field(default=400, ge=0)
    hf_token: str | None = None
    hf_dataset_repo: str | None = None
    hf_index_prefix: str = "index"
    hf_feedback_prefix: str = "feedback"
    feedback_flush_interval_s: float = Field(default=30.0, gt=0.0, allow_inf_nan=False)
    feedback_flush_batch_size: int = Field(default=10, ge=1)
    warmup_models_on_startup: bool = False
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

    @field_validator(
        "gemini_api_key",
        "admin_token",
        "openai_compat_url",
        "openai_compat_api_key",
        "hf_token",
        "hf_dataset_repo",
        mode="before",
    )
    @classmethod
    def _blank_str_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("hf_dataset_repo")
    @classmethod
    def _validate_hf_dataset_repo(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _HF_REPO_RE.match(value) or ".." in value.split("/"):
            raise ValueError(
                "hf_dataset_repo phải có định dạng 'owner/name' hợp lệ, không chứa '..'."
            )
        owner, repo = value.split("/", 1)
        if owner in {".", ".."} or repo in {".", ".."} or ".." in value:
            raise ValueError("hf_dataset_repo không hợp lệ.")
        return value

    @field_validator("hf_index_prefix", "hf_feedback_prefix", mode="before")
    @classmethod
    def _validate_hf_prefix(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.strip().strip("/")
        if not cleaned:
            raise ValueError("Prefix trên Hugging Face Dataset không được rỗng.")
        parts = cleaned.split("/")
        for part in parts:
            if not part or part in {".", ".."} or not _HF_PREFIX_SEG_RE.match(part):
                raise ValueError(f"Prefix HF không hợp lệ: {value!r}")
        return "/".join(parts)

    @field_validator(
        "gemini_temperature",
        "openai_compat_temperature",
        "openai_compat_max_tokens",
        "openai_compat_timeout",
        "trusted_proxy_hops",
        "rate_limit_rpm",
        "daily_chat_limit",
        "feedback_flush_interval_s",
        "feedback_flush_batch_size",
        mode="before",
    )
    @classmethod
    def _reject_bool_openai_compat_numbers(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Không chấp nhận giá trị boolean cho tham số số.")
        return value

    @field_validator("rerank_model", "openai_compat_max_tokens", mode="before")
    @classmethod
    def _normalize_rerank_model(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned or cleaned.lower() == "none":
                return None
            return cleaned
        return value

    @field_validator("gemini_temperature", "openai_compat_temperature", mode="before")
    @classmethod
    def _normalize_openai_compat_temperature(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if cleaned.lower() == "none":
                return None
            return cleaned
        return value

    @field_validator("openai_compat_model", mode="before")
    @classmethod
    def _validate_openai_compat_model(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("openai_compat_model không được rỗng.")
            return cleaned
        return value
