import json
import re
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ctut_rag.config import Settings

DEFAULT_EVENT_LOG_PATH = Path("data/logs/events.jsonl")
_FORBIDDEN_KEY = "tool_arguments"
_LOG_LOCK = threading.Lock()

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+84|0)(?:[\s.\-]?\d){8,10}(?!\w)")
_MSSV_RE = re.compile(
    r"(?i)\b(?:mssv|ma\s*sv|mã\s*sv|mã\s*sinh\s*viên)\s*[:#\-]?\s*[A-Za-z0-9\-]{4,16}\b"
)
_STANDALONE_ID_RE = re.compile(r"(?<![\w/\-\.])\d{7,12}(?![\w/\-\.])")
_GRADE_PREFIX_RE = re.compile(
    r"(?i)(\b(?:điểm(?:\s+(?:thi|rèn\s+luyện|tổng\s+kết|trung\s+bình))?|"
    r"diem(?:\s+(?:thi|ren\s+luyen|tong\s+ket|trung\s+binh))?|"
    r"gpa4?|đtb(?:tl|hk)?|dtbtl|dtbhk|đrl|drl|tín\s+chỉ|tin\s+chi|"
    r"score10|score|point4|credits?|conduct_score|semester_credits|attempt)"
    r"\s*[:=\-]?\s*)([-+]?\d+(?:[.,]\d+)?)(?!\w)"
)
_GRADE_POSTFIX_RE = re.compile(
    r"(?i)(?<![\w/\-.])([-+]?\d+(?:[.,]\d+)?)(\s*(?:điểm|diem|tín\s+chỉ|tin\s+chi|tc|credits?|đrl|drl))\b"
)


def redact_for_log(text: str) -> str:
    """Redact emails, phone numbers, student IDs, and numbers next to grade/credit labels."""
    if not text:
        return ""
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    masked = _MSSV_RE.sub("[REDACTED_ID]", masked)
    masked = _STANDALONE_ID_RE.sub("[REDACTED_ID]", masked)
    masked = _GRADE_POSTFIX_RE.sub(r"[REDACTED_NUM]\2", masked)
    masked = _GRADE_PREFIX_RE.sub(r"\1[REDACTED_NUM]", masked)
    return masked


def _contains_forbidden_key(obj: Any) -> bool:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if isinstance(k, str) and k.strip().casefold() == _FORBIDDEN_KEY:
                return True
            if _contains_forbidden_key(v):
                return True
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        return any(_contains_forbidden_key(item) for item in obj)
    return False


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_for_log(value)
    if isinstance(value, Mapping):
        return {
            (redact_for_log(k) if isinstance(k, str) else k): _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_redact_value(item) for item in value]
    return value


def log_event(
    event: Mapping[str, Any],
    *,
    settings: Settings | None = None,
    consent: bool = False,
    log_path: Path | None = None,
) -> bool:
    """Persist a privacy-redacted JSONL event ONLY when server and user consent are both True."""
    if not isinstance(event, Mapping):
        raise ValueError("event phải là ánh xạ JSON.")
    if _contains_forbidden_key(event):
        raise ValueError("Không được phép ghi trường 'tool_arguments' vào log.")

    cfg = settings or Settings(_env_file=None)
    if cfg.log_consent is not True or consent is not True:
        return False

    target = Path(log_path) if log_path is not None else DEFAULT_EVENT_LOG_PATH
    sanitized = _redact_value(event)
    line = json.dumps(sanitized, ensure_ascii=False)
    with _LOG_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
            handle.flush()
    return True
