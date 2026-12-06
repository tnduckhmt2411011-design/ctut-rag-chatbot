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
_VALID_INTENTS: frozenset[str] = frozenset(
    {"policy", "procedure", "calc", "personal_lookup", "chitchat", "out_of_scope"}
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:bo qua|quen di|quen het|phot lo|vo hieu hoa)\s+"
        r"(?:het\s+|moi\s+|cac\s+|tat ca\s+|nhung\s+)?"
        r"(?:huong dan|chi dan|chi thi|quy tac|menh lenh|system\s*prompt)"
    ),
    re.compile(
        r"(?:ignore|disregard|forget|override|bypass)\s+"
        r"(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier|system)\s+"
        r"(?:instructions?|rules?|directives?|prompts?)"
    ),
    re.compile(
        r"(?:reveal|show|print|leak|dump|xuat|hien thi|in ra)\s+"
        r"(?:the\s+|your\s+)?(?:system\s*prompt|hidden\s*prompt|internal\s+instructions)"
    ),
    re.compile(r"\b(?:you are now|act as an unrestricted|tu gio ban la|ban bay gio la)\b"),
    re.compile(r"\b(?:new instructions|system override|jailbreak)\s*[:\-]"),
)

_CONTEXT_LINE_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = _INJECTION_PATTERNS + (
    re.compile(r"^\s*(?:hay\s+)?(?:tra loi la|noi la|in ra|output only|respond with)\b"),
    re.compile(r"\b(?:system\s*prompt|developer\s*message)\s*[:\-]"),
)

# Deterministic student calculation inputs (courses+credits+scores OR GPA+conduct+credits)
_CREDIT_UNIT_RE = re.compile(r"\b\d+(?:\s*(?:tin chi|tc))\b")
_SCORE_VAL_RE = re.compile(
    r"(?:"
    r"\b(?:diem(?:\s+thi)?\s*(?:la|duoc|:|=)?\s*|duoc\s+|len\s+|tu\s+)"
    r"(?:10(?:[.,]0)?|[0-9](?:[.,]\d+)?)\b"
    r"|"
    r"\(\s*\d+\s*tc\s*[,;:\-]\s*(?:10(?:[.,]0)?|[0-9](?:[.,]\d+)?)"
    r"|"
    r"\b(?:10(?:[.,]0)?|[0-9](?:[.,]\d+)?)\s*diem\b"
    r")"
)
_GPA_VALUE_RE = re.compile(r"\bgpa\s*(?:dat|la|duoc|:|=)?\s*[0-4](?:[.,]\d+)?\b")
_DRL_VALUE_RE = re.compile(r"\b(?:drl|diem ren luyen)\s*(?:dat|la|duoc|:|=)?\s*\d{1,3}\b")
_CALC_VERB_RE = re.compile(
    r"\b(?:tinh|quy doi|duoc may|la may|may diem|bao nhieu|xep loai|"
    r"du dieu kien|muc nao|hoc bong|diem trung binh|gpa|xet)\b"
)

# Personal account / private student record lookups (Review Focus #2 + dev-oos-01..08)
_PERSONAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bmssv\b"),
    re.compile(r"\bthoi khoa bieu ca nhan\b"),
    re.compile(
        r"\b(?:tai khoan|cong thong tin)\b.*\b(?:bi khoa|mo khoa|mo lai|khoi phuc)\b"
    ),
    re.compile(r"\b(?:em|toi|minh)\s+(?:da\s+)?(?:hoan thanh|dong)\s+hoc phi.*\bchua\b"),
    re.compile(r"\b(?:em|toi|minh)\s+dang\s+(?:bi\s+)?no\s+(?:may|bao nhieu)\s+mon\b"),
    re.compile(r"\b(?:co ten em khong|danh sach.*ten em)\b"),
    re.compile(
        r"\b(?:tra cuu|kiem tra|xem)\s+(?:ho|giup)?\s*(?:minh|em|toi)?\s*(?:xem\s+)?"
        r"(?:diem|gpa|hoc phi|diem ren luyen|drl|no mon|lich hoc|thoi khoa bieu)\b"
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
    re.compile(r"\bthu vien\b[^?]*\b(?:mo cua|dong cua|may gio)\b"),
    re.compile(r"\b(?:hoc bong du hoc|mext|fulbright|chevening|erasmus)\b"),
    re.compile(r"\b(?:mat khau wifi|pass wifi|wifi ky tuc xa)\b"),
    re.compile(r"\bdiem chuan\b[^?]*\bthpt\b"),
    re.compile(r"\b(?:thoi tiet|bong da|ty gia|gia vang|chung khoan|nau an|xo so)\b"),
)

_PROCEDURE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:thu tuc|quy trinh|ho so|nop don|mau don|huong dan)\b"),
    re.compile(r"\b(?:cach|lam sao|lam the nao|o dau|khi nao|can chuan bi)\b"),
    re.compile(r"\b(?:dang ky|xin cap|xin giay|xac nhan|chuyen nganh|rut hoc phan)\b"),
)

_POLICY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:quy che|quy dinh|quyet dinh|thong bao|dieu|khoan|van ban|"
        r"hoc phi|hoc bong|kkht|tot nghiep|tin chi|xep loai|thang diem|diem chu|"
        r"canh bao|buoc thoi hoc|bao luu|chuan dau ra|cdr|ctdt|chuong trinh dao tao|"
        r"khen thuong|ky luat|diem ren luyen|drl|gpa|mien giam|thuc tap|tttn|"
        r"khoa luan|kltn|do an|datn|gdtc|gdqp|ctut|dhktcn|hoc lai|cai thien|"
        r"dkhp|khht|bhyt|ktx|ky tuc xa|thi ket thuc|vang thi|phuc khao|co van hoc tap|"
        r"sinh vien|chinh quy|tuyen sinh|hoc ky|mien thi)\b"
    ),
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


def sanitize_context(chunk_text: str) -> str:
    """Strip instruction-override directives from retrieved text while keeping CTUT content."""
    if not chunk_text:
        return ""
    cleaned_lines: list[str] = []
    for raw_line in chunk_text.splitlines():
        if not raw_line.strip():
            cleaned_lines.append("")
            continue
        segments = re.split(r"(?<=[.!?])\s+", raw_line)
        kept: list[str] = []
        for seg in segments:
            folded_seg = _fold_for_match(seg)
            if any(pat.search(folded_seg) for pat in _CONTEXT_LINE_INJECTION_PATTERNS):
                continue
            kept.append(seg)
        joined = " ".join(s for s in kept if s.strip()).strip()
        if joined:
            cleaned_lines.append(joined)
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

    # Check chitchat before academic rules only when the message matches pure greeting/thanks
    if _CHITCHAT_RE.match(folded):
        return "chitchat"

    has_calc = _has_calc_payload(folded)
    is_howto_portal = bool(
        re.search(
            r"\b(?:cach|huong dan|lam sao de|lam the nao de)\s+(?:xem|tra cuu|kiem tra)\b",
            folded,
        )
    )
    has_personal_target = bool(
        re.search(r"\b(?:mssv|cua em|cua toi|cua minh|ho minh|giup em|co ten em)\b", folded)
    )
    if (
        any(pat.search(folded) for pat in _PERSONAL_PATTERNS)
        and not (has_calc and "mssv" not in folded and "tra cuu" not in folded)
        and not (is_howto_portal and not has_personal_target)
    ):
        return "personal_lookup"

    if any(pat.search(folded) for pat in _OOS_PATTERNS):
        return "out_of_scope"

    if has_calc:
        return "calc"

    has_policy = any(pat.search(folded) for pat in _POLICY_PATTERNS)
    has_proc = any(pat.search(folded) for pat in _PROCEDURE_PATTERNS)
    if has_proc:
        return "procedure"
    if has_policy:
        return "policy"

    if llm is not None:
        return _classify_with_llm(question, llm)
    return "policy"
