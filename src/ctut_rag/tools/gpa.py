import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ctut_rag.tools.rules import Band, GradingRules, ensure_rules_verified

_ONE_DECIMAL = Decimal("0.1")
_TWO_DECIMALS = Decimal("0.01")
_SPACE_RE = re.compile(r"\s+")


class InvalidInputError(ValueError):
    """Raised when student-supplied course/score input is invalid."""


@dataclass(frozen=True, slots=True)
class Course:
    """Single course attempt provided by a student for deterministic GPA calculation."""

    name: str
    credits: int
    score10: float
    category: str = "normal"
    attempt: int = 1


@dataclass(slots=True)
class GpaResult:
    """Deterministic 4-point GPA calculation result with per-course breakdown."""

    gpa4: float
    total_credits: int
    classification: str
    breakdown: list[dict[str, Any]]


def _to_decimal_score(score10: float, *, label: str) -> Decimal:
    if (
        isinstance(score10, bool)
        or not isinstance(score10, (int, float))
        or not math.isfinite(score10)
    ):
        raise InvalidInputError(f"Điểm hệ 10 của môn '{label}' phải là số thực hữu hạn.")
    dec = Decimal(str(score10))
    if dec < Decimal("0") or dec > Decimal("10"):
        raise InvalidInputError(
            f"Điểm hệ 10 của môn '{label}' phải nằm trong khoảng [0, 10]."
        )
    rounded = dec.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)
    return Decimal("0.0") if rounded == 0 else rounded


def _normalize_key(text: str) -> str:
    return _SPACE_RE.sub(" ", unicodedata.normalize("NFC", text).strip()).casefold()


def _lookup_band(
    rounded_score: Decimal,
    ordered_bands: Sequence[tuple[Decimal, str, Decimal, float]],
) -> tuple[str, Decimal, float]:
    for min_dec, letter, point4_dec, point4_float in ordered_bands:
        if rounded_score >= min_dec:
            return letter, point4_dec, point4_float
    raise ValueError("Bảng quy đổi điểm trong quy chế không bao phủ tới ngưỡng 0.0.")


def _prepare_bands(bands: Sequence[Band]) -> list[tuple[Decimal, str, Decimal, float]]:
    ordered = sorted(bands, key=lambda b: b.min_score, reverse=True)
    return [
        (
            Decimal(str(b.min_score)),
            b.letter,
            Decimal(str(0.0 if b.point4 == 0.0 else b.point4)),
            0.0 if b.point4 == 0.0 else float(b.point4),
        )
        for b in ordered
    ]


def score_to_grade(score10: float, rules: GradingRules) -> tuple[str, float]:
    """Convert a 10-point score (rounded to 1 decimal place) to ``(letter, point4)``."""
    ensure_rules_verified(rules)
    rounded = _to_decimal_score(score10, label="học phần")
    letter, _point4_dec, point4_float = _lookup_band(rounded, _prepare_bands(rules.bands))
    return letter, point4_float


def _classify_gpa(gpa4: Decimal, rules: GradingRules) -> str:
    ordered = sorted(rules.classification, key=lambda item: item[0], reverse=True)
    for min_gpa, label in ordered:
        if gpa4 >= Decimal(str(min_gpa)):
            return label
    raise ValueError("Bảng xếp loại học lực trong quy chế không bao phủ tới ngưỡng 0.0.")


def _validate_course(course: Course, index: int) -> tuple[str, int, float, Decimal, str, int]:
    if not isinstance(course, Course):
        raise InvalidInputError(f"Mục học phần thứ {index} không đúng định dạng Course.")
    if not isinstance(course.name, str) or not course.name.strip():
        raise InvalidInputError(f"Tên học phần thứ {index} không được rỗng.")
    clean_name = unicodedata.normalize("NFC", course.name.strip())

    if (
        isinstance(course.credits, bool)
        or not isinstance(course.credits, int)
        or course.credits < 1
    ):
        raise InvalidInputError(
            f"Số tín chỉ của môn '{clean_name}' phải là số nguyên dương (>= 1)."
        )
    if (
        isinstance(course.attempt, bool)
        or not isinstance(course.attempt, int)
        or course.attempt < 1
    ):
        raise InvalidInputError(
            f"Lần học (attempt) của môn '{clean_name}' phải là số nguyên dương (>= 1)."
        )
    if not isinstance(course.category, str) or not course.category.strip():
        raise InvalidInputError(f"Loại học phần (category) của môn '{clean_name}' không được rỗng.")

    rounded_score = _to_decimal_score(course.score10, label=clean_name)
    clean_raw_score = 0.0 if course.score10 == 0 else float(course.score10)
    clean_cat = unicodedata.normalize("NFC", course.category.strip())
    return clean_name, course.credits, clean_raw_score, rounded_score, clean_cat, course.attempt


def compute_gpa(courses: Sequence[Course], rules: GradingRules) -> GpaResult:
    """Compute credit-weighted 4-point GPA deterministically using verified CTUT rules."""
    ensure_rules_verified(rules)
    if isinstance(courses, (str, bytes)) or not isinstance(courses, Sequence):
        raise InvalidInputError("Danh sách học phần phải là một dãy hợp lệ.")
    if not courses:
        raise InvalidInputError("Danh sách học phần không được rỗng.")

    ordered_bands = _prepare_bands(rules.bands)
    excluded_set = {_normalize_key(cat) for cat in rules.excluded_categories}
    parsed: list[dict[str, Any]] = []
    groups: dict[str, list[int]] = {}

    for idx, course in enumerate(courses):
        clean_name, credits, raw_score, rounded_score, clean_cat, attempt = _validate_course(
            course, idx + 1
        )
        letter, point4_dec, point4_float = _lookup_band(rounded_score, ordered_bands)
        is_excluded = _normalize_key(clean_cat) in excluded_set
        key = _normalize_key(clean_name)

        entry = {
            "index": idx,
            "key": key,
            "name": clean_name,
            "credits": credits,
            "score10": raw_score,
            "rounded_score10": float(rounded_score),
            "rounded_score10_dec": rounded_score,
            "letter": letter,
            "point4": point4_float,
            "point4_dec": point4_dec,
            "category": clean_cat,
            "attempt": attempt,
            "is_excluded": is_excluded,
        }
        parsed.append(entry)
        groups.setdefault(key, []).append(idx)

    # Validate consistency across repeated attempts and select the winning attempt per course.
    counted_indices: set[int] = set()
    for _key, idxs in groups.items():
        first = parsed[idxs[0]]
        seen_attempts: set[int] = {first["attempt"]}
        for idx in idxs[1:]:
            other = parsed[idx]
            if other["attempt"] in seen_attempts:
                raise InvalidInputError(
                    f"Môn '{other['name']}' bị trùng số lần học (attempt); "
                    "mỗi lần học lại cần có số lần học khác nhau."
                )
            seen_attempts.add(other["attempt"])
            if other["credits"] != first["credits"]:
                raise InvalidInputError(
                    f"Môn '{other['name']}' có số tín chỉ không nhất quán giữa các lần học."
                )
            if other["is_excluded"] != first["is_excluded"]:
                raise InvalidInputError(
                    f"Môn '{other['name']}' có loại học phần không nhất quán giữa các lần học."
                )

        if first["is_excluded"]:
            continue

        if rules.retake_policy == "highest":
            winner_idx = max(
                idxs,
                key=lambda i: (
                    parsed[i]["point4_dec"],
                    parsed[i]["rounded_score10_dec"],
                    parsed[i]["attempt"],
                    i,
                ),
            )
        else:
            winner_idx = max(idxs, key=lambda i: (parsed[i]["attempt"], i))
        counted_indices.add(winner_idx)

    total_credits = 0
    weighted_points = Decimal("0")
    breakdown: list[dict[str, Any]] = []

    for entry in parsed:
        idx = entry["index"]
        if entry["is_excluded"]:
            counted = False
            reason = "excluded_category"
        elif idx in counted_indices:
            counted = True
            reason = "counted"
            total_credits += entry["credits"]
            weighted_points += entry["point4_dec"] * Decimal(entry["credits"])
        else:
            counted = False
            reason = "superseded_retake"

        breakdown.append(
            {
                "name": entry["name"],
                "credits": entry["credits"],
                "score10": entry["score10"],
                "rounded_score10": entry["rounded_score10"],
                "letter": entry["letter"],
                "point4": entry["point4"],
                "category": entry["category"],
                "attempt": entry["attempt"],
                "counted": counted,
                "reason": reason,
            }
        )

    if total_credits == 0:
        raise InvalidInputError(
            "Không có học phần tính GPA nào (tất cả học phần đều thuộc diện không tính vào ĐTB)."
        )

    gpa4_dec = (weighted_points / Decimal(total_credits)).quantize(
        _TWO_DECIMALS, rounding=ROUND_HALF_UP
    )
    if gpa4_dec == 0:
        gpa4_dec = Decimal("0.00")
    classification = _classify_gpa(gpa4_dec, rules)
    return GpaResult(
        gpa4=float(gpa4_dec),
        total_credits=total_credits,
        classification=classification,
        breakdown=breakdown,
    )
