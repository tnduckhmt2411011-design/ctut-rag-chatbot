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


def _extract_first_attempt_minimums(
    breakdown: list[dict[str, Any]],
) -> tuple[float | None, float | None]:
    """Return lowest first-attempt (score10, point4) across non-excluded courses."""
    earliest_by_course: dict[str, dict[str, Any]] = {}
    for entry in breakdown:
        if entry.get("reason") == "excluded_category":
            continue
        key = _normalize_course_key(str(entry["name"]))
        prev = earliest_by_course.get(key)
        if prev is None or int(entry["attempt"]) < int(prev["attempt"]):
            earliest_by_course[key] = entry
    if not earliest_by_course:
        return None, None
    min_score10 = min(float(item["rounded_score10"]) for item in earliest_by_course.values())
    min_point4 = min(float(item["point4"]) for item in earliest_by_course.values())
    return min_score10, min_point4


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
        gpa_result = compute_gpa(_to_courses(payload.courses), rules)
        min_score10, min_point4 = _extract_first_attempt_minimums(gpa_result.breakdown)
        sch_result = check_scholarship(
            gpa_result.gpa4,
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
