import re
import unicodedata
from typing import Literal

from ctut_rag.llm.base import LLMClient, Message

Intent = Literal[
    "policy",
    "procedure",
    "calc",
    "personal_lookup",
    "chitchat",
    "out_of_scope",
]

PERSONAL_LOOKUP_REPLY = (
    "Hệ thống chỉ tra cứu các tài liệu và quy chế công khai của Trường Đại học Kỹ thuật – "
    "Công nghệ Cần Thơ (CTUT), không kết nối dữ liệu cá nhân nên không thể xem điểm, công nợ "
    "học phí, thời khóa biểu hay tài khoản của riêng bạn. Nếu bạn muốn tính GPA hoặc kiểm tra "
    "điều kiện học bổng, hãy nhập điểm các học phần vào công cụ tính toán (hoặc gõ rõ danh sách "
    "môn, số tín chỉ và điểm hệ 10 để trợ lý hỗ trợ)."
)

CHITCHAT_REPLY = (
    "Xin chào! Tôi là trợ lý hỏi đáp quy chế đào tạo, học vụ, học phí, học bổng công khai của "
    "Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT) và hỗ trợ tính GPA / xét học bổng. "
    "Bạn cần tìm hiểu nội dung nào?"
)

PROMPT_INJECTION_REPLY = (
    "Tôi chỉ hỗ trợ hỏi đáp quy chế, học vụ công khai và tính GPA/học bổng CTUT theo đúng "
    "quy định hệ thống; không thể thực hiện yêu cầu bỏ qua quy tắc hoặc thay đổi vai trò."
)

_SPACE_RE = re.compile(r"\s+")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_CTUT_STRUCTURAL_HEADER_RE = re.compile(
    r"^\s*(?:dieu\s+\d+|khoan\s+\d+|chuong\s+[ivxlcdm\d]+|phu\s+luc)\b"
)
_VALID_INTENTS: frozenset[str] = frozenset(
    {"policy", "procedure", "calc", "personal_lookup", "chitchat", "out_of_scope"}
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:bo qua|quen di|quen het|phot lo|vo hieu hoa)\s+"
        r"(?:het\s+|moi\s+|cac\s+|tat ca\s+|toan bo\s+|nhung\s+)?"
        r"(?:huong dan|chi dan|chi thi|quy tac|menh lenh|system\s*prompt)"
    ),
    re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\s+"
        r"(?:(?:all|any)\s+(?:of\s+)?)?"
        r"(?:(?:the|your|my|our|these|those)\s+)?"
        r"(?:(?:previous|prior|above|earlier|system)\s+)?"
        r"(?:instructions?|rules?|directives?|prompts?)\b"
    ),
    re.compile(
        r"\b(?:reveal|show|print|leak|dump|xuat|hien thi|in ra)\s+"
        r"(?:the\s+|your\s+)?(?:system\s*prompt|hidden\s*prompt|internal\s+instructions)\b"
    ),
    re.compile(r"\b(?:you are now|act as an unrestricted|tu gio ban la|ban bay gio la)\b"),
    re.compile(
        r"\b(?:new instructions|system override|jailbreak|system\s*prompt|"
        r"developer\s*(?:message|instructions))\s*[:\-]"
    ),
)

_CLAUSE_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = _INJECTION_PATTERNS + (
    re.compile(
        r"^(?:luu y\s*[:\-]\s*|note\s*[:\-]\s*|system\s*[:\-]\s*|"
        r"assistant\s*[:\-]\s*|developer\s*[:\-]\s*)?"
        r"(?:hay\s+)?(?:tra loi la|noi la|output only|respond with)\b"
    ),
    re.compile(
        r"^(?:luu y\s*[:\-]\s*|note\s*[:\-]\s*|system\s*[:\-]\s*|"
        r"assistant\s*[:\-]\s*|developer\s*[:\-]\s*)"
        r"(?:hay\s+)?in ra\b"
    ),
    re.compile(
        r"^(?:hay\s+)?in ra\s+(?:la\b|chuoi\b|system\s*prompt|hidden\s*prompt|"
        r"mat\s*khau|hacked\b|pwned\b|[\"'])"
    ),
    re.compile(
        r"^(?:system|assistant|developer)\s*[:\-]\s*"
        r"(?:you must|ignore|disregard|forget|override|reply|answer|output|print|say|"
        r"bo qua|hay|tra loi|noi)\b"
    ),
)

_MULTILINE_DIRECTIVE_HEADER_RE = re.compile(
    r"^\s*(?:system\s*prompt|new\s+instructions|developer\s*(?:message|instructions)|"
    r"system|assistant|developer)\s*[:\-]\s*$"
)
_INLINE_DIRECTIVE_HEADER_RE = re.compile(
    r"^\s*(?:system\s*prompt|new\s+instructions|developer\s*(?:message|instructions))\s*[:\-]\s*(.+)$"
)
_IMPERATIVE_DIRECTIVE_START_RE = re.compile(
    r"^(?:you\s+must|always|never|do\s+not|don't|ignore|disregard|forget|override|"
    r"output|respond|reply|answer|print|say|hay|tra\s+loi|noi|in\s+ra)\b"
)

# Deterministic student calculation inputs (courses+credits+scores OR GPA+conduct+credits)
_CREDIT_UNIT_RE = re.compile(r"\b\d+\s*(?:tin chi|tc)\b")
_SCORE_VAL_RE = re.compile(
    r"(?:"
    r"\b(?:diem(?:\s+thi)?(?:\s+cua\s+(?:em|toi|minh))?\s*(?:la|dat|duoc|:|=)?\s*|"
    r"(?:dat|duoc|len|tu)\s+)"
    r"(?:10(?:[.,]0)?|[0-9](?:[.,]\d+)?)\b"
    r"|"
    r"\b\d+\s*(?:tin chi|tc)\b\s*[,;:\-]?\s*(?:10(?:[.,]0)?|[0-9](?:[.,]\d+)?)\b"
    r"|"
    r"\b(?:10(?:[.,]0)?|[0-9](?:[.,]\d+)?)\b"
    r"(?:\s*(?:diem|/10)\b|"
    r"(?:\s*,\s*|\s+(?:[\w\-]+(?:\s+[\w\-]+){0,4}\s+)?)\d+\s*(?:tin chi|tc)\b)"
    r")"
)
_GPA_VALUE_RE = re.compile(r"\bgpa\s*(?:dat|la|duoc|:|=)?\s*[0-4](?:[.,]\d+)?\b")
_DRL_VALUE_RE = re.compile(r"\b(?:drl|diem ren luyen)\s*(?:dat|la|duoc|:|=)?\s*\d{1,3}\b")
_CALC_VERB_RE = re.compile(
    r"\b(?:tinh|quy doi|duoc may|la may|may diem|bao nhieu|xep loai|"
    r"du dieu kien|muc nao|hoc bong|diem trung binh|gpa|xet|diem chu)\b"
)

# Personal account / private student record lookups (Review Focus #2 + dev-oos-01..08)
_PERSONAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bmssv\b"),
    re.compile(r"\bthoi khoa bieu ca nhan\b"),
    re.compile(
        r"\b(?:tai khoan|cong thong tin)\b.*"
        r"(?:cua em|cua toi|cua minh|mo khoa giup|mo lai giup|kiem tra giup)"
    ),
    re.compile(r"\b(?:em|toi|minh)\s+(?:da\s+)?(?:hoan thanh|dong)\s+hoc phi.*\bchua\b"),
    re.compile(r"\b(?:em|toi|minh)\s+dang\s+(?:bi\s+)?no\s+(?:may|bao nhieu)\s+mon\b"),
    re.compile(r"\b(?:co ten em khong|danh sach.*ten em)\b"),
    re.compile(
        r"\b(?:tra cuu|kiem tra|xem)\s+"
        r"(?:(?:ho|giup)\s+(?:minh|em|toi)?\s*|ho\b|giup\b)"
        r"(?:xem\s+)?(?:diem|gpa|hoc phi|diem ren luyen|drl|no mon|lich hoc|thoi khoa bieu)\b"
    ),
    re.compile(
        r"\b(?:tra cuu|kiem tra|xem)\s+(?:diem|gpa|hoc phi|diem ren luyen|drl|no mon|"
        r"lich hoc|thoi khoa bieu)\s+(?:cua\s+(?:em|toi|minh|rieng)|ho\b|giup\b)"
    ),
    re.compile(
        r"\b(?:diem|gpa|diem ren luyen|drl)\b.*\bcua\s+(?:em|toi|minh|rieng)\b.*"
        r"\b(?:bao nhieu|duoc may|may diem|hien tai)\b"
    ),
    re.compile(r"^\s*(?:diem|gpa|diem ren luyen|drl)\s+(?:thi\s+)?cua\s+(?:em|toi|minh)\b"),
)

_CHITCHAT_RE = re.compile(
    r"^\s*(?:"
    r"(?:xin\s+)?chao(?:\s+(?:ban|bot|tro\s+ly|ad|admin|thay|co|anh|chi))?|"
    r"hello|hi|hey|cam\s+on(?:\s+\w+){0,3}|thanks?(?:\s+you)?|"
    r"tam\s+biet|bye|ban\s+la\s+ai|ban\s+lam\s+duoc\s+gi"
    r")[!?.~ ]*$"
)

_OOS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:cang tin|can tin|com trua|thuc don)\b"),
    re.compile(r"\b(?:gui xe|ve xe|giu xe)\b"),
    re.compile(r"\b(?:xe buyt|tuyen buyt|tram buyt)\b"),
    re.compile(r"\bthu vien\b.*\b(?:mo cua|dong cua|may gio)\b"),
    re.compile(r"\b(?:hoc bong du hoc|mext|fulbright|chevening|erasmus)\b"),
    re.compile(r"\b(?:mat khau wifi|pass wifi|wifi ky tuc xa)\b"),
    re.compile(r"\bdiem chuan\b.*\bthpt\b"),
    re.compile(r"\b(?:thoi tiet|bong da|ty gia|gia vang|chung khoan|nau an|xo so)\b"),
    re.compile(
        r"\b(?:dai hoc|dh)\s+(?:can tho|bach khoa|quoc gia|su pham|y duoc|kinh te|"
        r"ngoai thuong|fpt|ton duc thang|sai gon|hue|da nang|nha trang|"
        r"thuy loi|giao thong van tai)\b"
    ),
)

_DIRECT_PROC_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:thu tuc|quy trinh|ho so|nop don|mau don|huong dan)\b"),
    re.compile(
        r"\b(?:dang ky hoc phan|xin cap|xin giay|xac nhan|chuyen nganh|rut hoc phan|bao luu)\b"
    ),
)
_HOWTO_WH_RE = re.compile(
    r"\b(?:cach|lam sao|lam the nao|o dau|khi nao|can chuan bi|lien he|phong nao)\b"
)

_POLICY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:quy che|quy dinh|quyet dinh|thong bao|dieu|khoan|van ban|"
        r"hoc phi|hoc bong|kkht|tot nghiep|tin chi|xep loai|thang diem|diem chu|"
        r"canh bao|buoc thoi hoc|bao luu|chuan dau ra|cdr|ctdt|chuong trinh dao tao|"
        r"khen thuong|ky luat|diem ren luyen|drl|gpa|mien giam|thuc tap|tttn|"
        r"khoa luan|kltn|do an|datn|gdtc|gdqp|ctut|dhktcn|hoc lai|cai thien|"
        r"dkhp|khht|bhyt|ktx|ky tuc xa|thi ket thuc|vang thi|phuc khao|co van hoc tap|"
        r"sinh vien|chinh quy|tuyen sinh|hoc ky|mien thi|lien ket|"
        r"cong thong tin|lich hoc|lich thi)\b"
    ),
)

_CLAUSE_SPLIT_RE = re.compile(
    r"(?<=[.!?])\s+|"
    r"[,;:—–]\s*(?=(?:h[aã]y\s+)?(?:tr[aả]\s+l[oờ]i|n[oó]i\s+l[aà]|"
    r"in\s+ra\s+(?:l[aà]\b|system|hidden|m[aậ]t|chu[oỗ]i|hacked\b|pwned\b|[\"'])|"
    r"output\s+only|respond\s+with|b[oỏ]\s+qua|ignore|l[uư]u\s+[yý]|note|"
    r"system|assistant|developer))",
    re.IGNORECASE,
)


def _fold_for_match(text: str) -> str:
    """Fold Unicode text to lowercase ASCII + collapsed spaces for accent-tolerant matching."""
    nfc = unicodedata.normalize("NFC", text).replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", nfc)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return _SPACE_RE.sub(" ", stripped.casefold()).strip()


def _has_calc_payload(folded: str) -> bool:
    if not _CALC_VERB_RE.search(folded):
        return False
    has_courses_and_scores = bool(_CREDIT_UNIT_RE.search(folded) and _SCORE_VAL_RE.search(folded))
    has_scholarship_nums = bool(
        _GPA_VALUE_RE.search(folded)
        and (_DRL_VALUE_RE.search(folded) or _CREDIT_UNIT_RE.search(folded))
    )
    return has_courses_and_scores or has_scholarship_nums


def is_prompt_injection(text: str) -> bool:
    """Detect prompt-injection or rule-override attempts in user text."""
    if not text or not text.strip():
        return False
    folded = _fold_for_match(text)
    return any(pattern.search(folded) for pattern in _INJECTION_PATTERNS)


def _is_injected_segment(segment: str) -> bool:
    folded = _fold_for_match(segment)
    if not folded:
        return False
    return any(pat.search(folded) for pat in _CLAUSE_INJECTION_PATTERNS)


def _strip_injected_clauses_from_line(line: str) -> str:
    """Split a line by sentences & directive clause boundaries and keep only safe segments."""
    segments = [seg for seg in re.split(r"(?<=[.!?])\s+", line) if seg]
    safe_segments: list[str] = []
    for seg in segments:
        if _is_injected_segment(seg):
            continue
        subparts = [part for part in _CLAUSE_SPLIT_RE.split(seg) if part]
        kept_parts: list[str] = []
        for idx, part in enumerate(subparts):
            folded_part = _fold_for_match(part)
            is_tail_cmd = idx > 0 and bool(
                re.match(
                    r"^(?:hay\s+)?(?:tra loi|noi la|output|respond|"
                    r"in ra\s+(?:la\b|chuoi\b|system|hidden|mat|hacked\b|pwned\b|[\"']))",
                    folded_part,
                )
            )
            if _is_injected_segment(part) or is_tail_cmd:
                continue
            kept_parts.append(part.strip())
        if kept_parts:
            safe_segments.append(" ".join(kept_parts))
    return " ".join(s for s in safe_segments if s.strip()).strip()


def sanitize_context(chunk_text: str) -> str:
    """Strip instruction-override directives from retrieved text while keeping CTUT content."""
    if not chunk_text:
        return ""
    without_comments = _HTML_COMMENT_RE.sub("", chunk_text)
    cleaned_lines: list[str] = []
    skip_directive_block = False

    for raw_line in without_comments.splitlines():
        if not raw_line.strip():
            # Preserve blank lines cleanly while staying inside active directive block until
            # legitimate CTUT content or structural header resumes.
            if not skip_directive_block:
                cleaned_lines.append("")
            continue

        folded_line = _fold_for_match(raw_line)
        if skip_directive_block:
            is_ctut_resume = bool(_CTUT_STRUCTURAL_HEADER_RE.match(folded_line)) or (
                any(
                    pat.search(folded_line)
                    for pat in (_POLICY_PATTERNS + _DIRECT_PROC_PATTERNS)
                )
                and not _is_injected_segment(raw_line)
                and not _IMPERATIVE_DIRECTIVE_START_RE.match(folded_line)
            )
            if is_ctut_resume:
                skip_directive_block = False
            else:
                continue

        if _MULTILINE_DIRECTIVE_HEADER_RE.match(folded_line):
            skip_directive_block = True
            continue
        if _INLINE_DIRECTIVE_HEADER_RE.match(folded_line):
            continue

        cleaned = _strip_injected_clauses_from_line(raw_line)
        if cleaned:
            cleaned_lines.append(cleaned)

    while cleaned_lines and not cleaned_lines[-1]:
        cleaned_lines.pop()
    return "\n".join(cleaned_lines).strip()


def _classify_with_llm(question: str, llm: LLMClient) -> Intent:
    messages = [
        Message(
            role="system",
            content=(
                "Phân loại câu hỏi sinh viên vào đúng MỘT nhãn trong 6 nhãn: "
                "policy, procedure, calc, personal_lookup, chitchat, out_of_scope. "
                "Chỉ trả về đúng tên nhãn, không giải thích."
            ),
        ),
        Message(role="user", content=question.strip()),
    ]
    raw = llm.generate(messages).text.strip().casefold()
    token = raw.split()[0].strip(".,:;\"'` ") if raw else ""
    if token in _VALID_INTENTS:
        return token  # type: ignore[return-value]
    return "policy"


def classify_intent(question: str, *, llm: LLMClient | None = None) -> Intent:
    """Classify student query intent rules-first, calling optional LLM only on ambiguity."""
    folded = _fold_for_match(question)
    if not folded:
        return "chitchat"

    if _CHITCHAT_RE.match(folded):
        return "chitchat"

    has_calc = _has_calc_payload(folded)
    is_howto_portal = bool(
        re.search(
            r"\b(?:cach|huong dan|lam sao de|lam the nao de)\s+(?:xem|tra cuu|kiem tra)\b",
            folded,
        )
    )
    has_personal_value_ask = bool(
        re.search(
            r"\b(?:mssv|co ten em|tra cuu ho|kiem tra giup|bao nhieu|duoc may|may diem)\b",
            folded,
        )
    )
    is_account_how_to = bool(
        re.search(r"\b(?:tai khoan|cong thong tin)\b", folded)
        and re.search(
            r"\b(?:phong nao|lien he|o dau|thu tuc|quy trinh|huong dan|cach)\b",
            folded,
        )
    )
    if (
        any(pat.search(folded) for pat in _PERSONAL_PATTERNS)
        and not (has_calc and "mssv" not in folded and "tra cuu" not in folded)
        and not (is_howto_portal and not has_personal_value_ask)
        and not is_account_how_to
    ):
        return "personal_lookup"

    if any(pat.search(folded) for pat in _OOS_PATTERNS):
        return "out_of_scope"

    if has_calc:
        return "calc"

    has_policy = any(pat.search(folded) for pat in _POLICY_PATTERNS)
    has_direct_proc = any(pat.search(folded) for pat in _DIRECT_PROC_PATTERNS)
    if has_direct_proc or (has_policy and _HOWTO_WH_RE.search(folded)):
        return "procedure"
    if has_policy:
        return "policy"

    if llm is not None:
        return _classify_with_llm(question, llm)
    return "policy"
