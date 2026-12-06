from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatMessage(BaseModel):
    """Single historical chat turn accepted by ``POST /chat``."""

    role: Literal["user", "assistant"]
    content: str

    @field_validator("content")
    @classmethod
    def _non_empty_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Nội dung tin nhắn lịch sử không được rỗng.")
        return cleaned


class ChatRequest(BaseModel):
    """Request payload for ``POST /chat``."""

    question: str
    history: list[ChatMessage] = Field(default_factory=list)
    cohort: int | None = Field(default=None, ge=1990, le=2100)

    @field_validator("cohort", mode="before")
    @classmethod
    def _reject_bool_cohort(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("cohort phải là số nguyên, không phải boolean.")
        return value

    @field_validator("question")
    @classmethod
    def _non_empty_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Câu hỏi không được rỗng.")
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


class ChatResponse(BaseModel):
    """Response payload for ``POST /chat``."""

    answer: str
    sources: list[SourceResponse]
    refused: bool


class HealthResponse(BaseModel):
    """Response payload for ``GET /health``."""

    status: Literal["ok"] = "ok"
