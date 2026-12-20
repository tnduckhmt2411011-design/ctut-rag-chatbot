from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ctut_rag.ingest.models import DocTier, FreshnessTag

MAX_QUESTION_CHARS = 1000
MAX_RAW_QUESTION_CHARS = 4096


class ChatRequest(BaseModel):
    """Request payload for ``POST /chat`` (server-managed sessions; no client history)."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(max_length=MAX_RAW_QUESTION_CHARS)
    session_id: str | None = None
    cohort: int | None = Field(default=None, ge=1990, le=2100)
    consent: bool = False

    @field_validator("cohort", mode="before")
    @classmethod
    def _reject_bool_cohort(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("cohort phải là số nguyên, không phải boolean.")
        return value

    @field_validator("consent", mode="before")
    @classmethod
    def _require_strict_bool_consent(cls, value: object) -> object:
        if not isinstance(value, bool):
            raise ValueError("consent phải là boolean.")
        return value

    @field_validator("session_id", mode="before")
    @classmethod
    def _normalize_session_id(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Câu hỏi không được rỗng.")
        if len(cleaned) > MAX_QUESTION_CHARS:
            raise ValueError(f"Câu hỏi không được vượt quá {MAX_QUESTION_CHARS} ký tự.")
        return cleaned


class SourceResponse(BaseModel):
    """Source citation item serialized in ``ChatResponse``."""

    doc_id: str
    title: str
    article: str | None = None
    page: int | None = None
    source_url: str | None = None
    snippet: str
    cited: bool
    issued_date: str | None = None
    doc_type: str | None = None
    doc_tier: DocTier = "primary"
    freshness: FreshnessTag = "current"
    superseded_by: str | None = None


class ChatResponse(BaseModel):
    """Response payload for ``POST /chat``."""

    answer: str
    sources: list[SourceResponse]
    refused: bool
    session_id: str


class HealthResponse(BaseModel):
    """Response payload for ``GET /health``."""

    status: Literal["ok"] = "ok"
    index_chunks: int = 0
