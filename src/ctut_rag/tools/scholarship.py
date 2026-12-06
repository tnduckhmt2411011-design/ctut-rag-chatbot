import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from ctut_rag.tools.gpa import InvalidInputError
from ctut_rag.tools.rules import GradingRules, ensure_scholarship_verified

_ONE_DECIMAL = Decimal("0.1")
_TWO_DECIMALS = Decimal("0.01")


@dataclass(slots=True)
class ScholarshipResult:
    """Deterministic scholarship eligibility and tier classification result."""

    eligible: bool
    tier: str | None
    reasons: list[str]


def _validate_decimal_bound(
    value: object,
    *,
    lo: Decimal,
    hi: Decimal,
    quant: Decimal,
    error_message: str,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InvalidInputError(error_message)
    dec = Decimal(str(value))
    if dec < lo or dec > hi:
        raise InvalidInputError(error_message)
    rounded = dec.quantize(quant, rounding=ROUND_HALF_UP)
    return Decimal("0").quantize(quant) if rounded == 0 else rounded


def check_scholarship(
    gpa4: float,
    conduct_score: int,
    semester_credits: int,
    rules: GradingRules,
    *,
    min_course_score10: float | None = None,
    min_course_point4: float | None = None,
    has_disciplinary_action: bool = False,
) -> ScholarshipResult:
    """Check CTUT scholarship eligibility and tier deterministically without calling any LLM."""
    sch = ensure_scholarship_verified(rules)

    gpa_dec = _validate_decimal_bound(
        gpa4,
        lo=Decimal("0"),
        hi=Decimal("4"),
        quant=_TWO_DECIMALS,
        error_message="Điểm trung bình học kỳ (GPA thang 4) phải là số thực trong khoảng [0, 4].",
    )
    if (
        isinstance(conduct_score, bool)
        or not isinstance(conduct_score, int)
        or conduct_score < 0
        or conduct_score > 100
    ):
        raise InvalidInputError("Điểm rèn luyện phải là số nguyên trong khoảng [0, 100].")
    if (
        isinstance(semester_credits, bool)
        or not isinstance(semester_credits, int)
        or semester_credits < 0
    ):
        raise InvalidInputError("Số tín chỉ đăng ký học kỳ phải là số nguyên không âm (>= 0).")
    if not isinstance(has_disciplinary_action, bool):
        raise InvalidInputError("Trạng thái kỷ luật (has_disciplinary_action) phải là boolean.")

    min_score10_dec: Decimal | None = None
    if min_course_score10 is not None:
        min_score10_dec = _validate_decimal_bound(
            min_course_score10,
            lo=Decimal("0"),
            hi=Decimal("10"),
            quant=_ONE_DECIMAL,
            error_message="Điểm thi lần 1 thấp nhất thang 10 phải là số thực trong khoảng [0, 10].",
        )

    min_point4_dec: Decimal | None = None
    if min_course_point4 is not None:
        min_point4_dec = _validate_decimal_bound(
            min_course_point4,
            lo=Decimal("0"),
            hi=Decimal("4"),
            quant=_TWO_DECIMALS,
            error_message="Điểm thi lần 1 thấp nhất thang 4 phải là số thực trong khoảng [0, 4].",
        )

    ordered_tiers = sorted(
        sch.tiers,
        key=lambda t: (Decimal(str(t.min_gpa)), t.min_conduct),
        reverse=True,
    )
    lowest = ordered_tiers[-1]
    lowest_gpa_dec = Decimal(str(lowest.min_gpa)).quantize(_TWO_DECIMALS, rounding=ROUND_HALF_UP)

    reasons: list[str] = []
    if semester_credits < sch.min_semester_credits:
        reasons.append(
            f"Số tín chỉ đăng ký trong học kỳ chính chưa đạt tối thiểu "
            f"{sch.min_semester_credits} tín chỉ."
        )
    if gpa_dec < lowest_gpa_dec:
        reasons.append(
            f"Điểm trung bình học kỳ (thang 4) chưa đạt mức tối thiểu "
            f"{lowest_gpa_dec:.2f} (loại {lowest.label})."
        )
    if conduct_score < lowest.min_conduct:
        reasons.append(
            f"Điểm rèn luyện chưa đạt mức tối thiểu {lowest.min_conduct} điểm "
            f"(loại {lowest.label})."
        )
    if (
        min_score10_dec is not None
        and sch.min_course_score10 is not None
        and min_score10_dec < Decimal(str(sch.min_course_score10))
    ):
        threshold_s10 = Decimal(str(sch.min_course_score10)).quantize(
            _ONE_DECIMAL, rounding=ROUND_HALF_UP
        )
        reasons.append(
            f"Có học phần có điểm thi lần 1 dưới ngưỡng tối thiểu {threshold_s10:.1f} "
            "(thang điểm 10)."
        )
    if (
        min_point4_dec is not None
        and sch.min_course_point4 is not None
        and min_point4_dec < Decimal(str(sch.min_course_point4))
    ):
        threshold_p4 = Decimal(str(sch.min_course_point4)).quantize(
            _ONE_DECIMAL, rounding=ROUND_HALF_UP
        )
        reasons.append(
            f"Có học phần có điểm thi lần 1 dưới ngưỡng tối thiểu {threshold_p4:.1f} "
            "(thang điểm 4)."
        )
    if has_disciplinary_action:
        reasons.append(
            "Sinh viên bị kỷ luật từ mức khiển trách trở lên không đủ điều kiện xét học bổng."
        )

    if reasons:
        return ScholarshipResult(eligible=False, tier=None, reasons=reasons)

    for tier in ordered_tiers:
        tier_gpa_dec = Decimal(str(tier.min_gpa)).quantize(_TWO_DECIMALS, rounding=ROUND_HALF_UP)
        if gpa_dec >= tier_gpa_dec and conduct_score >= tier.min_conduct:
            return ScholarshipResult(eligible=True, tier=tier.label, reasons=[])

    return ScholarshipResult(
        eligible=False,
        tier=None,
        reasons=["Không đạt điều kiện xếp loại của bất kỳ mức học bổng nào."],
    )
