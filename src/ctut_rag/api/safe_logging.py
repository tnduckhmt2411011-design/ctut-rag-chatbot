import json
import threading
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from ctut_rag._redaction import redact_for_log as redact_for_log
from ctut_rag.config import Settings

DEFAULT_EVENT_LOG_PATH = Path("data/logs/events.jsonl")
_FORBIDDEN_KEY = "tool_arguments"
_LOG_LOCK = threading.Lock()


def _contains_forbidden_key(obj: Any) -> bool:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if isinstance(k, str) and k.strip().casefold() == _FORBIDDEN_KEY:
                return True
            if _contains_forbidden_key(v):
                return True
    elif isinstance(obj, Collection) and not isinstance(obj, (str, bytes, bytearray)):
        for item in obj:
            if isinstance(item, str) and item.strip().casefold() == _FORBIDDEN_KEY:
                return True
            if _contains_forbidden_key(item):
                return True
    return False


def _redact_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_for_log(value)
    if isinstance(value, Mapping):
        return {
            (redact_for_log(k) if isinstance(k, str) else redact_for_log(str(k))): _redact_value(
                v
            )
            for k, v in value.items()
        }
    if isinstance(value, Collection) and not isinstance(value, (str, bytes, bytearray)):
        return [_redact_value(item) for item in value]
    return redact_for_log(str(value))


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
