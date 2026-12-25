import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ctut_rag.llm.base import ToolCall, ToolSpec
from ctut_rag.tools.gpa import Course, InvalidInputError, compute_gpa
from ctut_rag.tools.rules import (
    GradingRules,
    RuleNotVerifiedError,
    ScholarshipRules,
    _is_sentinel,
    _validate_classification,
    _validate_conduct_classification,
)
from ctut_rag.tools.scholarship import check_scholarship

TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="compute_gpa",
        description=(
            "Tính điểm trung bình (GPA thang 4), tổng tín chỉ tính điểm và xếp loại học lực "
            "theo quy chế CTUT từ danh sách học phần (tên môn, số tín chỉ, điểm hệ 10, loại "
            "học phần, lần học). Bắt buộc gọi công cụ này khi sinh viên cung cấp bảng điểm cần "
            "tính GPA."
        ),
        parameters={
            "type": "object",
            "properties": {
                "courses": {
                    "type": "array",
                    "description": "Danh sách các học phần cần tính GPA.",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {
                                "type": "string",
                                "description": (
                                    "Tên học phần (nếu cùng một môn có học lại hoặc cải thiện, "
                                    "phải giữ giống hệt nhau ở mọi lần học và chỉ khác 'attempt')."
                                ),
                            },
                            "credits": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Số tín chỉ của học phần (>= 1).",
                            },
                            "score10": {
                                "type": "number",
                                "minimum": 0,
                                "maximum": 10,
                                "description": "Điểm tổng kết hệ 10 (từ 0 đến 10).",
                            },
                            "category": {
                                "type": "string",
                                "enum": [
                                    "normal",
                                    "condition",
                                    "gdtc",
                                    "gdqp",
                                    "gdqp_an",
                                    "pass_only",
                                    "exempt",
                                ],
                                "description": (
                                    "Loại học phần: BẮT BUỘC đặt 'gdqp' (hoặc 'gdqp_an') cho "
                                    "Giáo dục Quốc phòng - An ninh (GDQP-AN), 'gdtc' cho "
                                    "Giáo dục thể chất (GDTC), hoặc 'condition'/'pass_only'/"
                                    "'exempt' cho học phần điều kiện/chỉ đạt (P)/miễn (R); "
                                    "chỉ dùng 'normal' cho học phần tính GPA."
                                ),
                            },
                            "attempt": {
                                "type": "integer",
                                "minimum": 1,
                                "description": (
                                    "Lần học (mặc định 1). Chỉ truyền nhiều bản ghi cùng tên "
                                    "môn với attempt=1, 2... khi đề bài nêu rõ học lại hoặc "
                                    "học cải thiện (giữ đúng thứ tự thời gian: attempt=1 là lần "
                                    "học đầu/điểm cũ, attempt=2 là lần học lại/cải thiện sau); "
                                    "không tự nhân đôi cùng một lần học."
                                ),
                            },
                        },
                        "required": ["name", "credits", "score10"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["courses"],
            "additionalProperties": False,
        },
    ),
    ToolSpec(
        name="check_scholarship",
        description=(
            "Kiểm tra điều kiện và xếp loại học bổng khuyến khích học tập (KKHT) CTUT theo "
            "quy chế hiện hành từ GPA học kỳ thang 4, điểm rèn luyện thang 100 và số tín chỉ "
            "đăng ký học kỳ chính; trả về kết quả đủ/không đủ điều kiện, mức học bổng (tier), "
            "lý do (reasons), xếp loại học lực (gpa_classification) và xếp loại điểm rèn luyện "
            "(conduct_classification). Bắt buộc gọi công cụ này khi sinh viên hỏi xét học bổng "
            "kèm số liệu."
        ),
        parameters={
            "type": "object",
            "properties": {
                "gpa4": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 4,
                    "description": "Điểm trung bình học kỳ thang 4 (từ 0 đến 4).",
                },
                "conduct_score": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 100,
                    "description": "Điểm rèn luyện thang 100 (từ 0 đến 100).",
                },
                "semester_credits": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Tổng số tín chỉ đăng ký trong học kỳ chính.",
                },
                "min_course_score10": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 10,
                    "description": (
                        "Điểm thi lần 1 thấp nhất thang 10 (chỉ truyền nếu sinh viên có nêu)."
                    ),
                },
                "min_course_point4": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 4,
                    "description": (
                        "Điểm thi lần 1 thấp nhất thang 4 (chỉ truyền nếu sinh viên có nêu)."
                    ),
                },
                "has_disciplinary_action": {
                    "type": "boolean",
                    "description": (
                        "True nếu sinh viên bị kỷ luật từ mức khiển trách trở lên (mặc định false)."
                    ),
                },
            },
            "required": ["gpa4", "conduct_score", "semester_credits"],
            "additionalProperties": False,
        },
    ),
]


_ALLOWED_COMPUTE_GPA_KEYS = frozenset({"courses"})
_ALLOWED_COURSE_KEYS = frozenset({"name", "credits", "score10", "category", "attempt"})
_ALLOWED_SCHOLARSHIP_KEYS = frozenset(
    {
        "gpa4",
        "conduct_score",
        "semester_credits",
        "min_course_score10",
        "min_course_point4",
        "has_disciplinary_action",
    }
)


def _reject_extra_keys(
    mapping: Mapping[Any, Any],
    allowed: frozenset[str],
    *,
    error_message: str,
) -> None:
    for key in mapping:
        if not isinstance(key, str) or key not in allowed:
            raise InvalidInputError(error_message)


def _coerce_tool_int(value: object, *, error_message: str) -> int:
    """Accept exact ints or whole-number JSON floats (e.g. ``3.0``); reject bools/fractions."""
    if isinstance(value, bool):
        raise InvalidInputError(error_message)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    raise InvalidInputError(error_message)


def _coerce_tool_float(value: object, *, error_message: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InvalidInputError(error_message)
    return float(value)


_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_MAJOR_MODIFIER_RE = re.compile(
    r"(?:^|\s)(?:sinh ly|quan ly|kinh te|khoa hoc|to chuc thi dau|ly luan|phuong phap|"
    r"lich su|luat|tam ly|de cuong)\b"
)
_GDQP_RE = re.compile(
    r"\bgdqp(?:an)?\d*\b|\bqpan\d*\b|\bgd\s*qp(?:\s*an)?\b|"
    r"\bgiao\s+duc\s+qp(?:\s*an)?\b|\bgiao\s+duc\s+quoc\s+phong\b|"
    r"\bqp\s+an\b|\bquoc\s+phong(?:\s+va)?\s+an\s+ninh\b"
)
_GDTC_RE = re.compile(
    r"\bgdtc\d*\b|\bgd\s+tc\b|\bgd\s+the\s+chat\b|\bgiao\s+duc\s+tc\b|"
    r"\bgiao\s+duc\s+the\s+chat\b|\bthe\s+duc\s+the\s+thao\b"
)


def _normalize_course_label(text: str) -> str:
    nfc = unicodedata.normalize("NFC", text).replace("đ", "d").replace("Đ", "D")
    stripped = "".join(
        ch for ch in unicodedata.normalize("NFD", nfc) if unicodedata.category(ch) != "Mn"
    )
    return _NON_ALNUM_RE.sub(" ", stripped.lower()).strip()


def infer_excluded_category(course_name: str, rules: GradingRules) -> str | None:
    """Infer an excluded GDQP/GDTC category from an unambiguous CTUT course name."""
    if not isinstance(rules, GradingRules):
        return None
    raw_excluded = rules.excluded_categories
    if isinstance(raw_excluded, (str, bytes)) or not isinstance(raw_excluded, Sequence):
        return None
    excluded_lookup: dict[str, str] = {}
    for item in raw_excluded:
        if isinstance(item, str) and item.strip():
            key = item.strip().casefold()
            if key not in excluded_lookup:
                excluded_lookup[key] = item
    if not excluded_lookup:
        return None

    normalized = _normalize_course_label(course_name)
    if not normalized or _MAJOR_MODIFIER_RE.search(normalized):
        return None

    if _GDQP_RE.search(normalized):
        candidates = ("gdqp", "gdqp_an", "condition")
    elif _GDTC_RE.search(normalized):
        candidates = ("gdtc", "condition")
    else:
        return None

    for candidate in candidates:
        if candidate in excluded_lookup:
            return excluded_lookup[candidate]
    return None


def _has_verified_provenance(values: Sequence[object]) -> bool:
    return all(isinstance(val, str) and val.strip() and not _is_sentinel(val) for val in values)


def classify_conduct_score(conduct_score: int, rules: GradingRules) -> str | None:
    """Classify a 100-point conduct score using verified scholarship conduct rules."""
    if (
        isinstance(conduct_score, bool)
        or not isinstance(conduct_score, int)
        or not (0 <= conduct_score <= 100)
    ):
        return None
    if not isinstance(rules, GradingRules) or not isinstance(rules.scholarship, ScholarshipRules):
        return None
    sch = rules.scholarship
    if not isinstance(sch.verified, bool) or sch.verified is not True:
        return None
    if not _has_verified_provenance(
        (sch.source_doc_id, sch.conduct_source_doc_id, sch.article, sch.cohort_applicable)
    ):
        return None
    if sch.conduct_classification is None:
        return None
    try:
        ordered = _validate_conduct_classification(
            sch.conduct_classification,
            context="ScholarshipRules",
            require_floor=False,
            expect_mapping=False,
        )
    except ValueError:
        return None
    for min_score, label in ordered:
        if conduct_score >= min_score:
            return label
    return None


def classify_gpa_score(gpa4: float, rules: GradingRules) -> str | None:
    """Classify a 4-point GPA (ROUND_HALF_UP to 2 decimals) using verified grading rules."""
    if isinstance(gpa4, bool) or not isinstance(gpa4, (int, float)) or not math.isfinite(gpa4):
        return None
    dec = Decimal(str(gpa4))
    if dec < Decimal("0") or dec > Decimal("4"):
        return None
    gpa_dec = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if gpa_dec == 0:
        gpa_dec = Decimal("0.00")
    if (
        not isinstance(rules, GradingRules)
        or not isinstance(rules.verified, bool)
        or not rules.verified
    ):
        return None
    if not _has_verified_provenance(
        (rules.source_doc_id, rules.article, rules.cohort_applicable)
    ):
        return None
    try:
        ordered = _validate_classification(
            rules.classification,
            context="GradingRules",
            require_floor=False,
            expect_mapping=False,
        )
    except ValueError:
        return None
    for min_gpa, label in ordered:
        if gpa_dec >= Decimal(str(min_gpa)):
            return unicodedata.normalize("NFC", label)
    return None


def _parse_courses(
    raw_courses: object,
    rules: GradingRules,
) -> tuple[list[Course], dict[str, str]]:
    if isinstance(raw_courses, (str, bytes)) or not isinstance(raw_courses, Sequence):
        raise InvalidInputError("Tham số 'courses' phải là danh sách các học phần.")
    if not raw_courses:
        raise InvalidInputError("Danh sách học phần không được rỗng.")

    parsed: list[Course] = []
    inferred_map: dict[str, str] = {}
    for idx, item in enumerate(raw_courses, start=1):
        if not isinstance(item, Mapping):
            raise InvalidInputError(f"Mục học phần thứ {idx} phải là đối tượng JSON.")
        _reject_extra_keys(
            item,
            _ALLOWED_COURSE_KEYS,
            error_message=f"Mục học phần thứ {idx} chứa tham số không được hỗ trợ.",
        )
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise InvalidInputError(f"Tên học phần thứ {idx} không được rỗng.")
        clean_name = name.strip()
        credits = _coerce_tool_int(
            item.get("credits"),
            error_message=f"Số tín chỉ của môn '{clean_name}' phải là số nguyên dương (>= 1).",
        )
        score10 = _coerce_tool_float(
            item.get("score10"),
            error_message=(
                f"Điểm hệ 10 của môn '{clean_name}' phải là số thực trong khoảng [0, 10]."
            ),
        )
        raw_category = item.get("category")
        if raw_category is None:
            inferred = infer_excluded_category(clean_name, rules)
            if inferred is not None:
                category = inferred
                inferred_map[clean_name] = inferred
            else:
                category = "normal"
        elif isinstance(raw_category, str):
            if raw_category.strip().casefold() == "normal":
                inferred = infer_excluded_category(clean_name, rules)
                if inferred is not None:
                    category = inferred
                    inferred_map[clean_name] = inferred
                else:
                    category = raw_category
            else:
                category = raw_category
        else:
            raise InvalidInputError(
                f"Loại học phần (category) của môn '{clean_name}' phải là chuỗi."
            )
        raw_attempt = item.get("attempt")
        if raw_attempt is None:
            attempt = 1
        else:
            attempt = _coerce_tool_int(
                raw_attempt,
                error_message=f"Lần học (attempt) của môn '{clean_name}' phải là số nguyên (>= 1).",
            )
        parsed.append(
            Course(
                name=clean_name,
                credits=credits,
                score10=score10,
                category=category,
                attempt=attempt,
            )
        )
    return parsed, inferred_map


def run_tool(call: ToolCall, rules: GradingRules) -> dict[str, Any]:
    """Dispatch a structured LLM ``ToolCall`` to a deterministic Python tool."""
    if not isinstance(call, ToolCall) or not isinstance(call.name, str):
        return {"error": "unknown_tool"}

    tool_name = call.name.strip()
    if tool_name not in ("compute_gpa", "check_scholarship"):
        return {"error": "unknown_tool"}

    if not isinstance(call.arguments, Mapping):
        return {"error": "Tham số công cụ phải là đối tượng JSON."}

    try:
        if tool_name == "compute_gpa":
            _reject_extra_keys(
                call.arguments,
                _ALLOWED_COMPUTE_GPA_KEYS,
                error_message="Tham số của công cụ compute_gpa chứa trường không được hỗ trợ.",
            )
            courses, inferred_map = _parse_courses(call.arguments.get("courses"), rules)
            payload = asdict(compute_gpa(courses, rules))
            if inferred_map:
                payload["inferred_categories"] = inferred_map
            return payload

        _reject_extra_keys(
            call.arguments,
            _ALLOWED_SCHOLARSHIP_KEYS,
            error_message="Tham số của công cụ check_scholarship chứa trường không được hỗ trợ.",
        )
        gpa4 = _coerce_tool_float(
            call.arguments.get("gpa4"),
            error_message="Điểm trung bình học kỳ (GPA thang 4) phải là số thực trong [0, 4].",
        )
        conduct_score = _coerce_tool_int(
            call.arguments.get("conduct_score"),
            error_message="Điểm rèn luyện phải là số nguyên trong khoảng [0, 100].",
        )
        semester_credits = _coerce_tool_int(
            call.arguments.get("semester_credits"),
            error_message="Số tín chỉ đăng ký học kỳ phải là số nguyên không âm (>= 0).",
        )
        raw_min_s10 = call.arguments.get("min_course_score10")
        min_course_score10 = (
            _coerce_tool_float(
                raw_min_s10,
                error_message=(
                    "Điểm thi lần 1 thấp nhất thang 10 phải là số thực trong khoảng [0, 10]."
                ),
            )
            if raw_min_s10 is not None
            else None
        )
        raw_min_p4 = call.arguments.get("min_course_point4")
        min_course_point4 = (
            _coerce_tool_float(
                raw_min_p4,
                error_message=(
                    "Điểm thi lần 1 thấp nhất thang 4 phải là số thực trong khoảng [0, 4]."
                ),
            )
            if raw_min_p4 is not None
            else None
        )
        raw_disc = call.arguments.get("has_disciplinary_action", False)
        if raw_disc is None:
            has_disciplinary_action = False
        elif isinstance(raw_disc, bool):
            has_disciplinary_action = raw_disc
        else:
            raise InvalidInputError(
                "Trạng thái kỷ luật (has_disciplinary_action) phải là boolean."
            )
        result = check_scholarship(
            gpa4,
            conduct_score,
            semester_credits,
            rules,
            min_course_score10=min_course_score10,
            min_course_point4=min_course_point4,
            has_disciplinary_action=has_disciplinary_action,
        )
        payload = asdict(result)
        gpa_cls = classify_gpa_score(gpa4, rules)
        if gpa_cls is not None:
            payload["gpa_classification"] = gpa_cls
        conduct_cls = classify_conduct_score(conduct_score, rules)
        if conduct_cls is not None:
            payload["conduct_classification"] = conduct_cls
        return payload
    except (InvalidInputError, RuleNotVerifiedError) as exc:
        return {"error": str(exc)}
