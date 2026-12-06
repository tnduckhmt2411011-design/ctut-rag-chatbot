import re
import unicodedata
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

from ctut_rag.tools.gpa import Course, InvalidInputError, compute_gpa
from ctut_rag.tools.rules import GradingRules, RuleNotVerifiedError, ensure_scholarship_verified
from ctut_rag.tools.scholarship import check_scholarship

UNVERIFIED_RULE_DETAIL = "Chưa có quy định trong tài liệu đã đối chiếu"
_SPACE_RE = re.compile(r"\s+")

router = APIRouter(prefix="/tools", tags=["tools"])


def get_rules(request: Request) -> GradingRules:
    """Resolve the active ``GradingRules`` instance attached to FastAPI state."""
    rules = getattr(request.app.state, "rules", None)
    if rules is None:
        raise RuntimeError("GradingRules chưa được khởi tạo trên app.state.")
    return rules


def _normalize_course_key(name: str) -> str:
    return _SPACE_RE.sub(" ", unicodedata.normalize("NFC", name).strip()).casefold()


def _extract_first_attempt_courses(
    courses: list[Course],
    breakdown: list[dict[str, Any]],
) -> tuple[list[Course], float, float]:
    """Validate QĐ 447 Điều 2 attempt=1 presence and return first-attempt courses & floors."""
    first_indices_by_key: dict[str, int] = {}
    excluded_keys: set[str] = set()
    display_name_by_key: dict[str, str] = {}
    first_entries: list[dict[str, Any]] = []

    for idx, entry in enumerate(breakdown):
        key = _normalize_course_key(str(entry["name"]))
        display_name_by_key.setdefault(key, str(entry["name"]))
        if entry.get("reason") == "excluded_category":
            excluded_keys.add(key)
            continue
        if int(entry["attempt"]) == 1:
            first_indices_by_key[key] = idx
            first_entries.append(entry)

    for key, display_name in display_name_by_key.items():
        if key in excluded_keys:
            continue
        if key not in first_indices_by_key:
            raise InvalidInputError(
                f"Môn '{display_name}' thiếu điểm thi lần thứ nhất (attempt=1) "
                "để xét học bổng theo QĐ 447/2025."
            )

    first_courses = [courses[idx] for idx in sorted(first_indices_by_key.values())]
    min_score10 = min(float(entry["rounded_score10"]) for entry in first_entries)
    min_point4 = min(float(entry["point4"]) for entry in first_entries)
    return first_courses, min_score10, min_point4


class CourseInput(BaseModel):
    """Single course entry submitted to direct deterministic ``/tools/*`` endpoints."""

    model_config = ConfigDict(extra="forbid")

    name: str
    credits: int
    score10: float
    category: str = "normal"
    attempt: int = 1

    @field_validator("credits", "attempt", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Giá trị phải là số nguyên, không phải boolean.")
        return value

    @field_validator("score10", mode="before")
    @classmethod
    def _reject_bool_float(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Điểm hệ 10 phải là số thực, không phải boolean.")
        return value


class GpaRequest(BaseModel):
    """Request payload for ``POST /tools/gpa``."""

    model_config = ConfigDict(extra="forbid")

    courses: list[CourseInput]


class GpaResponse(BaseModel):
    """Response payload mirroring ``GpaResult``."""

    gpa4: float
    total_credits: int
    classification: str
    breakdown: list[dict[str, Any]]


class ScholarshipRequest(BaseModel):
    """Request payload for ``POST /tools/scholarship``."""

    model_config = ConfigDict(extra="forbid")

    courses: list[CourseInput]
    conduct_score: int
    semester_credits: int
    has_disciplinary_action: bool = False

    @field_validator("conduct_score", "semester_credits", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Giá trị phải là số nguyên, không phải boolean.")
        return value

    @field_validator("has_disciplinary_action", mode="before")
    @classmethod
    def _require_strict_bool(cls, value: object) -> object:
        if not isinstance(value, bool):
            raise ValueError("has_disciplinary_action phải là boolean.")
        return value


class ScholarshipResponse(BaseModel):
    """Response payload mirroring ``ScholarshipResult``."""

    eligible: bool
    tier: str | None
    reasons: list[str]


def _to_courses(items: list[CourseInput]) -> list[Course]:
    return [
        Course(
            name=item.name,
            credits=item.credits,
            score10=item.score10,
            category=item.category,
            attempt=item.attempt,
        )
        for item in items
    ]


@router.post("/gpa", response_model=GpaResponse)
def tools_gpa(
    payload: GpaRequest,
    rules: Annotated[GradingRules, Depends(get_rules)],
) -> GpaResponse | JSONResponse:
    """Compute GPA deterministically on the project server without calling any LLM."""
    try:
        result = compute_gpa(_to_courses(payload.courses), rules)
    except RuleNotVerifiedError:
        return JSONResponse(status_code=501, content={"detail": UNVERIFIED_RULE_DETAIL})
    except InvalidInputError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    return GpaResponse(**asdict(result))


@router.post("/scholarship", response_model=ScholarshipResponse)
def tools_scholarship(
    payload: ScholarshipRequest,
    rules: Annotated[GradingRules, Depends(get_rules)],
) -> ScholarshipResponse | JSONResponse:
    """Compute GPA and check scholarship eligibility deterministically without calling any LLM."""
    try:
        ensure_scholarship_verified(rules)
        all_courses = _to_courses(payload.courses)
        full_gpa = compute_gpa(all_courses, rules)
        first_courses, min_score10, min_point4 = _extract_first_attempt_courses(
            all_courses,
            full_gpa.breakdown,
        )
        # QĐ 447/2025 Điều 2 khoản 1 uses first-attempt course scores only (not highest retakes).
        scholarship_gpa = compute_gpa(first_courses, rules)
        sch_result = check_scholarship(
            scholarship_gpa.gpa4,
            payload.conduct_score,
            payload.semester_credits,
            rules,
            min_course_score10=min_score10,
            min_course_point4=min_point4,
            has_disciplinary_action=payload.has_disciplinary_action,
        )
    except RuleNotVerifiedError:
        return JSONResponse(status_code=501, content={"detail": UNVERIFIED_RULE_DETAIL})
    except InvalidInputError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    return ScholarshipResponse(**asdict(sch_result))
