import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ctut_rag.tools.rules import GradingRules, ensure_rules_verified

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
            f"Điểm hệ 10 của môn '{label}' phải nằm trong khoảng [0, 10], nhận {score10}."
        )
    return dec.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)


def _normalize_course_key(name: str) -> str:
    return _SPACE_RE.sub(" ", name.strip()).casefold()


def score_to_grade(score10: float, rules: GradingRules) -> tuple[str, float]:
    """Convert a 10-point score (rounded to 1 decimal place) to ``(letter, point4)``."""
    ensure_rules_verified(rules)
    rounded = _to_decimal_score(score10, label="học phần")
    ordered_bands = sorted(rules.bands, key=lambda b: b.min_score, reverse=True)
    for band in ordered_bands:
        if rounded >= Decimal(str(band.min_score)):
            return band.letter, float(band.point4)
    raise InvalidInputError(
        f"Không tìm thấy bậc điểm phù hợp cho điểm {float(rounded)} trong quy chế hiện tại."
    )


def _classify_gpa(gpa4: Decimal, rules: GradingRules) -> str:
    ordered = sorted(rules.classification, key=lambda item: item[0], reverse=True)
    for min_gpa, label in ordered:
        if gpa4 >= Decimal(str(min_gpa)):
            return label
    raise InvalidInputError(
        f"Không tìm thấy xếp loại học lực phù hợp cho GPA {float(gpa4):.2f}."
    )


def _validate_course(course: Course, index: int) -> tuple[str, int, Decimal, str, int]:
    if not isinstance(course, Course):
        raise InvalidInputError(f"Mục học phần thứ {index} không đúng định dạng Course.")
    if not isinstance(course.name, str) or not course.name.strip():
        raise InvalidInputError(f"Tên học phần thứ {index} không được rỗng.")
    clean_name = course.name.strip()

    if (
        isinstance(course.credits, bool)
        or not isinstance(course.credits, int)
        or course.credits < 1
    ):
        raise InvalidInputError(
            f"Số tín chỉ của môn '{clean_name}' phải là số nguyên >= 1, nhận {course.credits!r}."
        )
    if (
        isinstance(course.attempt, bool)
        or not isinstance(course.attempt, int)
        or course.attempt < 1
    ):
        raise InvalidInputError(
            f"Lần học (attempt) của môn '{clean_name}' phải là số nguyên >= 1, "
            f"nhận {course.attempt!r}."
        )
    if not isinstance(course.category, str) or not course.category.strip():
        raise InvalidInputError(f"Loại học phần (category) của môn '{clean_name}' không được rỗng.")

    rounded_score = _to_decimal_score(course.score10, label=clean_name)
    return clean_name, course.credits, rounded_score, course.category.strip(), course.attempt


def compute_gpa(courses: Sequence[Course], rules: GradingRules) -> GpaResult:
    """Compute credit-weighted 4-point GPA deterministically using verified CTUT rules."""
    ensure_rules_verified(rules)
    if not courses:
        raise InvalidInputError("Danh sách học phần không được rỗng.")

    excluded_set = {cat.strip().casefold() for cat in rules.excluded_categories}
    parsed: list[dict[str, Any]] = []
    groups: dict[str, list[int]] = {}

    for idx, course in enumerate(courses):
        clean_name, credits, rounded_score, clean_cat, attempt = _validate_course(course, idx + 1)
        letter, point4 = score_to_grade(float(rounded_score), rules)
        is_excluded = clean_cat.casefold() in excluded_set
        key = _normalize_course_key(clean_name)

        entry = {
            "index": idx,
            "key": key,
            "name": clean_name,
            "credits": credits,
            "score10": float(course.score10),
            "rounded_score10": float(rounded_score),
            "rounded_score10_dec": rounded_score,
            "letter": letter,
            "point4": point4,
            "point4_dec": Decimal(str(point4)),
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
        for idx in idxs[1:]:
            other = parsed[idx]
            if other["credits"] != first["credits"]:
                raise InvalidInputError(
                    f"Môn '{other['name']}' có số tín chỉ không nhất quán giữa các lần học "
                    f"({first['credits']} vs {other['credits']})."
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
    classification = _classify_gpa(gpa4_dec, rules)
    return GpaResult(
        gpa4=float(gpa4_dec),
        total_credits=total_credits,
        classification=classification,
        breakdown=breakdown,
    )
