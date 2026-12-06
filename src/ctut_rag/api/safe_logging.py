import json
import re
import threading
import unicodedata
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from ctut_rag.config import Settings

DEFAULT_EVENT_LOG_PATH = Path("data/logs/events.jsonl")
_FORBIDDEN_KEY = "tool_arguments"
_LOG_LOCK = threading.Lock()

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+84|0)(?:[\s.\-]?\d){8,10}(?!\w)")
_MSSV_RE = re.compile(
    r"(?i)\b(?:mssv|mã\s*sv|ma\s*sv|mã\s*số\s*sinh\s*viên|ma\s*so\s*sinh\s*vien|"
    r"mã\s*sinh\s*viên|ma\s*sinh\s*vien)"
    r"(?:\s+(?:của|cua)?\s*(?:em|tôi|toi|mình|minh|sv|sinh\s+viên|sinh\s+vien))?"
    r"(?:\s*(?:[:=#\-]|\blà\b|\bla\b))?\s*"
    r"(?=[A-Za-z0-9\-]*\d)[A-Za-z0-9\-]{4,16}\b"
)
_STANDALONE_ID_RE = re.compile(r"(?<![\w/\-\.])\d{7,12}(?![\w/\-])(?!\.\w)")
_STRUCTURAL_REF_BEFORE_RE = re.compile(
    r"(?i)\b(?:điều|dieu|khoản|khoan|chương|chuong|"
    r"học\s*kỳ|hoc\s*ky|kỳ|ky|năm|nam|lần|lan|"
    r"quyết\s*định|quyet\s*dinh|qđ|qd|mức|muc)\s*$"
)
_BRIDGE_PHRASE = (
    r"(?:\s+(?:của\s+(?:em|tôi|mình)|cua\s+(?:em|toi|minh)|"
    r"tích\s+lũy|tich\s+luy|"
    r"(?:học\s+)?kỳ(?:\s+\d+)?|(?:hoc\s+)?ky(?:\s+\d+)?))*"
)
_CONNECTOR_OR_COLON = r"\s*(?:[:=\-]|là|đạt|được|la|dat|duoc)\s*"
_NAMED_COURSE_GRADE_RE = re.compile(
    r"(?i)(\b(?:điểm|diem)\s+(?:môn|mon)?(?:\s+[^\s,;:.=]+){1,5}"
    rf"{_CONNECTOR_OR_COLON})([-+]?\d+(?:[.,]\d+)?)(?!\w)"
)
_GRADE_PREFIX_RE = re.compile(
    r"(?i)(\b(?:"
    r"điểm(?:\s+(?:trung\s+bình(?:\s+(?:học\s+kỳ|tích\s+lũy))?|"
    r"thi(?:\s+(?:lần\s+\d+|kết\s+thúc))?|rèn\s+luyện|tổng\s+kết|hệ\s*(?:10|4))?)?|"
    r"diem(?:\s+(?:trung\s+binh(?:\s+(?:hoc\s+ky|tich\s+luy))?|"
    r"thi(?:\s+(?:lan\s+\d+|ket\s+thuc))?|"
    r"ren\s+luyen|tong\s+ket|he\s*(?:10|4))?)?|"
    r"gpa4?|đtb(?:tl|hk)?|dtbtl|dtbhk|đrl|drl|tín\s+chỉ|tin\s+chi|"
    r"score10|score|point4|credits?|conduct_score|semester_credits|attempt"
    rf"){_BRIDGE_PHRASE}(?:\s*(?:[:=\-]|là|đạt|được|la|dat|duoc))?\s*)([-+]?\d+(?:[.,]\d+)?)(?!\w)"
)
_GRADE_POSTFIX_RE = re.compile(
    r"(?i)(?<![\w/\-.])([-+]?\d+(?:[.,]\d+)?)"
    r"(\s*(?:điểm|diem|tín\s+chỉ|tin\s+chi|tc|credits?|đrl|drl))\b"
)
_TC_FOLLOWED_SCORE_RE = re.compile(
    r"(?i)(\b\d+\s*(?:tín\s+chỉ|tin\s+chi|tc)\b(?:\s*\))?"
    r"(?:\s*[,;:\-]|\s+(?:đạt|được|la|là|duoc|dat))?\s*)"
    r"([-+]?\d+(?:[.,]\d+)?)(?!\w)"
)
_PRE_COURSE_TC_SCORE_RE = re.compile(
    r"(?i)(?<![\w/\-.])([-+]?\d+(?:[.,]\d+)?)"
    r"(?!\s+(?:đạt|dat|được|duoc|là|la|trở|tro|quy|nêu|neu|môn|mon|"
    r"học\s+phần|hoc\s+phan)\b)"
    r"((?:,\s*|\s+)\d+\s*(?:tín\s+chỉ|tin\s+chi|tc)\b"
    r"|\s+[^\s,;:.()\[\]]+(?:\s+[^\s,;:.()\[\]]+){0,4}\s*"
    r"(?:\(\s*|\s+)\d+\s*(?:tín\s+chỉ|tin\s+chi|tc)\b(?:\s*\))?)"
)
_LETTER_SCORE_PAREN_RE = re.compile(
    r"(?i)(\b(?:bị|bi|đạt|dat|loại|loai|điểm|diem|mức|muc|hạng|hang)\s+"
    r"[A-DF][+-]?(?!\w)\s*\(\s*)([-+]?\d+(?:[.,]\d+)?)(\s*\))"
)
_RETAKE_REACH_RE = re.compile(
    r"(?i)(\b(?:(?:học|hoc|thi)\s+(?:lại|lai)|cải\s+thiện|cai\s+thien)\s+"
    r"(?:đạt|dat|được|duoc|lên|len)\s+)([-+]?\d+(?:[.,]\d+)?)(?!\w)"
)
_IMPROVE_RANGE_RE = re.compile(
    r"(?i)(\b(?:từ|tu)\s+)"
    r"(?:10(?:[.,]0+)?|\d(?:[.,]\d+)?)"
    r"(?!\w|\s*(?:%|tín\s*chỉ|tin\s*chi|tc|tuần|tuan|năm|nam|tháng|thang|"
    r"ngày|ngay|giờ|gio|tiết|tiet|triệu|trieu|nghìn|nghin|đồng|dong))"
    r"(\s+(?:lên|len)\s+)"
    r"(?:10(?:[.,]0+)?|\d(?:[.,]\d+)?)"
    r"(?!\w|\s*(?:%|tín\s*chỉ|tin\s*chi|tc|tuần|tuan|năm|nam|tháng|thang|"
    r"ngày|ngay|giờ|gio|tiết|tiet|triệu|trieu|nghìn|nghin|đồng|dong))"
)
_GRADE_LIST_SPAN_RE = re.compile(
    rf"(?i)(\b(?:điểm|diem|bảng\s+điểm|bang\s+diem|tính\s+gpa|tinh\s+gpa|gpa)"
    rf"{_BRIDGE_PHRASE}(?:\s+(?:là|la))?\s*[:=]\s*)"
    r"((?:(?!\b(?:điều|dieu|khoản|khoan|chương|chuong|theo|"
    r"quy\s+chế|quy\s+định|quy\s+che|quy\s+dinh|qđ|qd)\b)"
    r"[^\n!?])+)"
)
_LIST_SCORE_TOKEN_RE = re.compile(
    r"(?<![\w/\-.])([-+]?\d+(?:[.,]\d+)?)(?![\w/\-])(?!\.\w)"
)


def _redact_pre_course_tc(match: re.Match[str]) -> str:
    if _STRUCTURAL_REF_BEFORE_RE.search(match.string[: match.start()]):
        return match.group(0)
    return f"[REDACTED_NUM]{match.group(2)}"


def _redact_grade_list(match: re.Match[str]) -> str:
    prefix, body = match.group(1), match.group(2)

    def _replace_token(tok_match: re.Match[str]) -> str:
        tok = tok_match.group(1)
        if "." not in tok and "," not in tok:
            before = body[: tok_match.start()]
            after = body[tok_match.end() :]
            if _STRUCTURAL_REF_BEFORE_RE.search(before):
                return tok_match.group(0)
            if re.match(r"(?i)^\s+(?:đạt|dat|được|duoc)\b", after):
                return tok_match.group(0)
            if re.match(r"(?i)^\s*(?:là|la|:|=)\s*(?:\[REDACTED|[-+]?\d)", after):
                return tok_match.group(0)
        return "[REDACTED_NUM]"

    return f"{prefix}{_LIST_SCORE_TOKEN_RE.sub(_replace_token, body)}"


def redact_for_log(text: str) -> str:
    """Redact emails, phone numbers, student IDs, and numbers next to grade/credit labels."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFC", text)
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", normalized)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    masked = _MSSV_RE.sub("[REDACTED_ID]", masked)
    masked = _STANDALONE_ID_RE.sub("[REDACTED_ID]", masked)
    masked = _LETTER_SCORE_PAREN_RE.sub(r"\1[REDACTED_NUM]\3", masked)
    masked = _IMPROVE_RANGE_RE.sub(r"\1[REDACTED_NUM]\2[REDACTED_NUM]", masked)
    masked = _RETAKE_REACH_RE.sub(r"\1[REDACTED_NUM]", masked)
    masked = _PRE_COURSE_TC_SCORE_RE.sub(_redact_pre_course_tc, masked)
    masked = _TC_FOLLOWED_SCORE_RE.sub(r"\1[REDACTED_NUM]", masked)
    masked = _NAMED_COURSE_GRADE_RE.sub(r"\1[REDACTED_NUM]", masked)
    masked = _GRADE_POSTFIX_RE.sub(r"[REDACTED_NUM]\2", masked)
    masked = _GRADE_PREFIX_RE.sub(r"\1[REDACTED_NUM]", masked)
    masked = _GRADE_LIST_SPAN_RE.sub(_redact_grade_list, masked)
    return masked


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
