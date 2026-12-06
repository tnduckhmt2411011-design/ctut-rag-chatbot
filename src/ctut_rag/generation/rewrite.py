import re
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

from ctut_rag.generation.prompts import _normalize_history
from ctut_rag.llm.base import LLMClient, Message

DEFAULT_ABBREVIATIONS_PATH = Path(__file__).resolve().parents[3] / "rules" / "abbreviations.yaml"

REWRITE_SYSTEM_PROMPT = (
    "Bạn là bộ viết lại câu hỏi tìm kiếm cho hệ thống tra cứu quy chế, học vụ sinh viên.\n"
    "Nhiệm vụ: Dựa vào lịch sử hội thoại và câu hỏi nối tiếp của sinh viên, hãy viết lại "
    "câu hỏi nối tiếp thành MỘT câu hỏi tiếng Việt độc lập, ngắn gọn và đầy đủ ngữ cảnh "
    "(chủ đề, học phần, quy định, số hiệu văn bản hoặc khóa học nếu được nhắc ở lượt trước) "
    "để tìm kiếm tài liệu chính xác.\n"
    "Quy tắc bắt buộc:\n"
    "1. KHÔNG trả lời câu hỏi, KHÔNG thêm giải thích hay mở đầu.\n"
    "2. KHÔNG bịa thêm con số, điều khoản hoặc quy chế không xuất hiện trong hội thoại.\n"
    "3. Giữ nguyên ý định hỏi của lượt cuối; KHÔNG tự thêm tên trường dài dòng nếu lượt trước "
    "không cần phân biệt.\n"
    "4. Chỉ xuất đúng một dòng câu hỏi viết lại."
)

_MAX_REWRITE_HISTORY_MESSAGES = 6
_MATCHING_QUOTES: tuple[tuple[str, str], ...] = (
    ('"', '"'),
    ("'", "'"),
    ("`", "`"),
    ("“", "”"),
    ("‘", "’"),
)
_DASH_RE = re.compile(r"[–—−]")
_SPACE_RE = re.compile(r"\s+")
_PREFIX_RE = re.compile(
    r"^(?:câu hỏi viết lại|câu hỏi độc lập|rewritten query|query)\s*:\s*",
    flags=re.IGNORECASE,
)


def _norm_for_dup_check(text: str) -> str:
    nfc = unicodedata.normalize("NFC", text)
    unified_dashes = _DASH_RE.sub("-", nfc)
    return _SPACE_RE.sub(" ", unified_dashes).casefold().strip()


def load_abbreviations(path: Path | None = None) -> dict[str, str]:
    """Load and validate CTUT abbreviation mappings from YAML."""
    target = path if path is not None else DEFAULT_ABBREVIATIONS_PATH
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ValueError(f"Không thể đọc tệp từ viết tắt {target}: {exc}") from exc

    if not isinstance(raw, Mapping) or not isinstance(raw.get("abbreviations"), list):
        raise ValueError(f"Tệp {target} phải có khóa danh sách 'abbreviations'.")

    mapping: dict[str, str] = {}
    seen_folded: dict[str, str] = {}

    def _register(key: str, expansion: str) -> None:
        cleaned_key = key.strip()
        if not cleaned_key:
            raise ValueError(f"Từ viết tắt rỗng trong {target}.")
        folded = cleaned_key.casefold()
        existing = seen_folded.get(folded)
        if existing is not None and existing != expansion:
            raise ValueError(
                f"Trùng khóa viết tắt {cleaned_key!r} với nghĩa khác nhau trong {target}."
            )
        seen_folded[folded] = expansion
        mapping[cleaned_key] = expansion

    for idx, entry in enumerate(raw["abbreviations"], start=1):
        if not isinstance(entry, Mapping):
            raise ValueError(f"Mục viết tắt #{idx} trong {target} phải là đối tượng YAML.")
        abbr = entry.get("abbr")
        expansion = entry.get("expansion")
        source_doc_id = entry.get("source_doc_id")
        if not isinstance(abbr, str) or not abbr.strip():
            raise ValueError(f"Mục viết tắt #{idx} trong {target} thiếu 'abbr' hợp lệ.")
        if not isinstance(expansion, str) or not expansion.strip():
            raise ValueError(f"Mục viết tắt #{idx} trong {target} thiếu 'expansion' hợp lệ.")
        if not isinstance(source_doc_id, str) or not source_doc_id.strip():
            raise ValueError(
                f"Mục viết tắt {abbr!r} trong {target} phải có 'source_doc_id' "
                "(hoặc 'chưa có trong tài liệu')."
            )
        cleaned_exp = expansion.strip()
        _register(abbr, cleaned_exp)
        aliases = entry.get("aliases")
        if aliases is not None:
            if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
                raise ValueError(
                    f"Mục viết tắt {abbr!r} trong {target} có 'aliases' không phải danh sách chuỗi."
                )
            for alias in aliases:
                _register(alias, cleaned_exp)

    return mapping


def expand_abbreviations(text: str, mapping: Mapping[str, str]) -> str:
    """Replace whole-word abbreviations in a single non-cascading pass."""
    if not text or not mapping:
        return text

    normalized_text = unicodedata.normalize("NFC", text)
    lookup: dict[str, str] = {}
    ordered_keys: list[str] = []
    for key, value in mapping.items():
        cleaned_key = unicodedata.normalize("NFC", key.strip())
        if not cleaned_key:
            continue
        folded = cleaned_key.casefold()
        if folded not in lookup:
            ordered_keys.append(cleaned_key)
        lookup[folded] = unicodedata.normalize("NFC", value)

    if not ordered_keys:
        return normalized_text

    text_dup_norm = _norm_for_dup_check(normalized_text)
    ordered_keys.sort(key=len, reverse=True)
    # Protect hyphenated document codes (614/TB-ĐHKTCN, GDQP-AN1, TC-01) and domains (ctut.edu.vn).
    pattern = re.compile(
        r"(?<![\w\-–—])(?<!\w\.)(?:"
        + "|".join(re.escape(k) for k in ordered_keys)
        + r")(?![\w\-–—])(?!\.\w)",
        flags=re.IGNORECASE,
    )

    def _replace(match: re.Match[str]) -> str:
        raw_token = match.group(0)
        expansion = lookup[raw_token.casefold()]
        if _norm_for_dup_check(expansion) in text_dup_norm:
            return raw_token
        return expansion

    return pattern.sub(_replace, normalized_text)


def _strip_matching_quotes(text: str) -> str:
    candidate = text.strip()
    changed = True
    while changed and len(candidate) >= 2:
        changed = False
        for left, right in _MATCHING_QUOTES:
            if candidate.startswith(left) and candidate.endswith(right):
                candidate = candidate[len(left) : -len(right)].strip()
                changed = True
                break
    return candidate


def _clean_rewritten_output(raw_text: str) -> str:
    lines = [
        line.strip()
        for line in raw_text.splitlines()
        if line.strip() and not line.strip().startswith("```")
    ]
    for raw_line in lines:
        candidate = raw_line.lstrip("-*• \t").strip()
        while True:
            unquoted = _strip_matching_quotes(candidate)
            stripped = _PREFIX_RE.sub("", unquoted).strip()
            stripped = _strip_matching_quotes(stripped)
            if stripped == candidate:
                break
            candidate = stripped
        if candidate and any(ch.isalnum() for ch in candidate):
            return candidate
    return ""


def rewrite_query(
    question: str,
    history: Sequence[Message],
    llm: LLMClient,
) -> str:
    """Rewrite a follow-up question into a standalone query; skip LLM when history is empty."""
    cleaned_question = question.strip()
    if not cleaned_question:
        return question

    normalized_history = _normalize_history(history)
    if not normalized_history:
        return question

    recent = normalized_history[-_MAX_REWRITE_HISTORY_MESSAGES:]
    transcript_lines = [
        f"{'Sinh viên' if msg.role == 'user' else 'Trợ lý'}: {msg.content}"
        for msg in recent
    ]
    user_prompt = (
        "Lịch sử hội thoại gần nhất:\n"
        + "\n".join(transcript_lines)
        + f"\n\nCâu hỏi nối tiếp cần viết lại: {cleaned_question}"
    )
    messages = [
        Message(role="system", content=REWRITE_SYSTEM_PROMPT),
        Message(role="user", content=user_prompt),
    ]
    response = llm.generate(messages)
    rewritten = _clean_rewritten_output(response.text)
    return rewritten or question
