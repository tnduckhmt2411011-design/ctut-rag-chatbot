import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ctut_rag.api.safe_logging import redact_for_log

DEFAULT_FEEDBACK_PATH = Path("data/feedback.jsonl")
MAX_COMMENT_CHARS = 500
MAX_RAW_COMMENT_CHARS = 2000
_MESSAGE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_FEEDBACK_LOCK = threading.Lock()


class FeedbackRequest(BaseModel):
    """Request payload for ``POST /feedback`` (question text is never accepted)."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=MAX_RAW_COMMENT_CHARS)
    consent: bool = False

    @field_validator("consent", mode="before")
    @classmethod
    def _require_strict_bool_consent(cls, value: object) -> object:
        if not isinstance(value, bool):
            raise ValueError("consent phải là boolean.")
        return value

    @field_validator("message_id")
    @classmethod
    def _validate_message_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not _MESSAGE_ID_RE.match(cleaned):
            raise ValueError("message_id không hợp lệ.")
        return cleaned

    @field_validator("comment")
    @classmethod
    def _validate_comment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > MAX_COMMENT_CHARS:
            raise ValueError(f"Góp ý không được vượt quá {MAX_COMMENT_CHARS} ký tự.")
        return cleaned


class FeedbackResponse(BaseModel):
    """Response payload for ``POST /feedback``."""

    recorded: bool
    message_id: str


def build_redacted_feedback_row(payload: FeedbackRequest) -> dict[str, Any]:
    """Build a privacy-redacted feedback record without mutating disk or external state."""
    return {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "message_id": payload.message_id,
        "rating": payload.rating,
        "comment": redact_for_log(payload.comment) if payload.comment else None,
    }


def save_feedback_row(
    row: dict[str, Any],
    *,
    feedback_path: Path | None = None,
) -> None:
    """Append a pre-redacted feedback row atomically under the local file lock."""
    target = Path(feedback_path) if feedback_path is not None else DEFAULT_FEEDBACK_PATH
    line = json.dumps(row, ensure_ascii=False)
    with _FEEDBACK_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
            handle.flush()


def save_feedback(
    payload: FeedbackRequest,
    *,
    feedback_path: Path | None = None,
) -> bool:
    """Persist redacted feedback ONLY when consent is strictly True; never store questions."""
    if payload.consent is not True:
        return False

    save_feedback_row(build_redacted_feedback_row(payload), feedback_path=feedback_path)
    return True
