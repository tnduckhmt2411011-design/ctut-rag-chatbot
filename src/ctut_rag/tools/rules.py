import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

DEFAULT_GRADING_RULES_PATH = Path(__file__).resolve().parents[3] / "rules" / "grading.yaml"
UNVERIFIED_SENTINEL = "chưa có trong tài liệu"
_SPACE_RE = re.compile(r"\s+")


class RuleNotVerifiedError(ValueError):
    """Raised when grading/scholarship rules are unverified or missing source documents."""


@dataclass(frozen=True, slots=True)
class Band:
    """Single 10-point threshold mapping to a letter grade and 4-point value."""

    min_score: float
    letter: str
    point4: float


@dataclass(frozen=True, slots=True)
class ScholarshipTier:
    """Minimum GPA (4-point) and conduct score (100-point) required for a scholarship tier."""

    label: str
    min_gpa: float
    min_conduct: int


@dataclass(frozen=True, slots=True)
class ScholarshipRules:
    """Verified (or explicitly unverified) CTUT scholarship eligibility & tier rules."""

    source_doc_id: str
    article: str
    cohort_applicable: str
    verified: bool
    min_semester_credits: int
    tiers: list[ScholarshipTier]
    conduct_source_doc_id: str | None = None
    min_course_score10: float | None = None
    min_course_point4: float | None = None
    conduct_classification: list[tuple[int, str]] | None = None


@dataclass(frozen=True, slots=True)
class GradingRules:
    """Verified (or explicitly unverified) CTUT grading rule table loaded from YAML."""

    source_doc_id: str
    article: str
    cohort_applicable: str
    verified: bool
    bands: list[Band]
    classification: list[tuple[float, str]]
    excluded_categories: list[str]
    retake_policy: Literal["highest", "latest"]
    scholarship: ScholarshipRules | None = None


def _require_real(value: object, *, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} phải là số thực hữu hạn, nhận {value!r}.")
    num = float(value)
    if num < lo or num > hi:
        raise ValueError(f"{name} phải nằm trong [{lo}, {hi}], nhận {num!r}.")
    return 0.0 if num == 0.0 else num


def _require_int_range(value: object, *, name: str, lo: int, hi: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} phải là số nguyên, nhận {value!r}.")
    if value < lo or (hi is not None and value > hi):
        upper = str(hi) if hi is not None else "+inf"
        raise ValueError(f"{name} phải nằm trong [{lo}, {upper}], nhận {value!r}.")
    return value


def _normalize_text_key(text: str) -> str:
    return _SPACE_RE.sub(" ", unicodedata.normalize("NFC", text).strip()).casefold()


def _is_sentinel(text: str) -> bool:
    return _normalize_text_key(text) == _normalize_text_key(UNVERIFIED_SENTINEL)


def _validate_bands(
    raw_bands: object,
    *,
    context: str,
    require_floor: bool,
    expect_mapping: bool,
) -> list[Band]:
    if isinstance(raw_bands, (str, bytes)) or not isinstance(raw_bands, Sequence):
        raise ValueError(f"{context}: 'bands' phải là danh sách.")
    bands: list[Band] = []
    seen_min_scores: set[float] = set()
    for idx, entry in enumerate(raw_bands, start=1):
        if expect_mapping:
            if not isinstance(entry, Mapping):
                raise ValueError(f"{context}: bands[{idx}] phải là đối tượng YAML.")
            raw_min = entry.get("min_score")
            raw_letter = entry.get("letter")
            raw_point4 = entry.get("point4")
        else:
            if not isinstance(entry, Band):
                raise ValueError(f"{context}: bands[{idx}] phải là đối tượng Band.")
            raw_min, raw_letter, raw_point4 = entry.min_score, entry.letter, entry.point4
        min_score = _require_real(raw_min, name=f"bands[{idx}].min_score", lo=0.0, hi=10.0)
        point4 = _require_real(raw_point4, name=f"bands[{idx}].point4", lo=0.0, hi=4.0)
        if not isinstance(raw_letter, str) or not raw_letter.strip():
            raise ValueError(f"{context}: bands[{idx}].letter không hợp lệ.")
        if min_score in seen_min_scores:
            raise ValueError(f"{context}: trùng ngưỡng min_score={min_score} trong bands.")
        seen_min_scores.add(min_score)
        bands.append(Band(min_score=min_score, letter=raw_letter.strip(), point4=point4))
    bands.sort(key=lambda b: b.min_score, reverse=True)
    if require_floor and (not bands or bands[-1].min_score > 0.0):
        raise ValueError(f"{context}: bảng 'bands' phải bao phủ tới ngưỡng 0.0.")
    return bands


def _validate_classification(
    raw_cls: object,
    *,
    context: str,
    require_floor: bool,
    expect_mapping: bool,
) -> list[tuple[float, str]]:
    if isinstance(raw_cls, (str, bytes)) or not isinstance(raw_cls, Sequence):
        raise ValueError(f"{context}: 'classification' phải là danh sách.")
    classification: list[tuple[float, str]] = []
    seen_min_gpas: set[float] = set()
    for idx, entry in enumerate(raw_cls, start=1):
        if expect_mapping:
            if not isinstance(entry, Mapping):
                raise ValueError(f"{context}: classification[{idx}] phải là đối tượng YAML.")
            raw_min, raw_label = entry.get("min_gpa"), entry.get("label")
        else:
            if (
                not isinstance(entry, Sequence)
                or isinstance(entry, (str, bytes))
                or len(entry) != 2
            ):
                raise ValueError(
                    f"{context}: classification[{idx}] phải là cặp (min_gpa, label)."
                )
            raw_min, raw_label = entry[0], entry[1]
        min_gpa = _require_real(raw_min, name=f"classification[{idx}].min_gpa", lo=0.0, hi=4.0)
        if not isinstance(raw_label, str) or not raw_label.strip():
            raise ValueError(f"{context}: classification[{idx}].label không hợp lệ.")
        if min_gpa in seen_min_gpas:
            raise ValueError(f"{context}: trùng ngưỡng min_gpa={min_gpa} trong classification.")
        seen_min_gpas.add(min_gpa)
        classification.append((min_gpa, raw_label.strip()))
    classification.sort(key=lambda item: item[0], reverse=True)
    if require_floor and (not classification or classification[-1][0] > 0.0):
        raise ValueError(f"{context}: bảng 'classification' phải bao phủ tới ngưỡng 0.0.")
    return classification


def _validate_excluded_categories(raw_excluded: object, *, context: str) -> list[str]:
    if (
        isinstance(raw_excluded, (str, bytes))
        or not isinstance(raw_excluded, Sequence)
        or not all(isinstance(c, str) for c in raw_excluded)
    ):
        raise ValueError(f"{context}: 'excluded_categories' phải là danh sách chuỗi.")
    return [unicodedata.normalize("NFC", c.strip()) for c in raw_excluded if c.strip()]


def _validate_scholarship_tiers(
    raw_tiers: object,
    *,
    context: str,
    require_non_empty: bool,
    expect_mapping: bool,
) -> list[ScholarshipTier]:
    if isinstance(raw_tiers, (str, bytes)) or not isinstance(raw_tiers, Sequence):
        raise ValueError(f"{context}: 'scholarship.tiers' phải là danh sách.")
    tiers: list[ScholarshipTier] = []
    seen_labels: set[str] = set()
    for idx, entry in enumerate(raw_tiers, start=1):
        if expect_mapping:
            if not isinstance(entry, Mapping):
                raise ValueError(f"{context}: scholarship.tiers[{idx}] phải là đối tượng YAML.")
            raw_label = entry.get("label")
            raw_gpa = entry.get("min_gpa")
            raw_conduct = entry.get("min_conduct")
        else:
            if not isinstance(entry, ScholarshipTier):
                raise ValueError(
                    f"{context}: scholarship.tiers[{idx}] phải là đối tượng ScholarshipTier."
                )
            raw_label, raw_gpa, raw_conduct = entry.label, entry.min_gpa, entry.min_conduct

        if not isinstance(raw_label, str) or not raw_label.strip():
            raise ValueError(f"{context}: scholarship.tiers[{idx}].label không hợp lệ.")
        clean_label = unicodedata.normalize("NFC", raw_label.strip())
        label_key = _normalize_text_key(clean_label)
        if label_key in seen_labels:
            raise ValueError(f"{context}: trùng mức học bổng '{clean_label}' trong tiers.")
        seen_labels.add(label_key)

        min_gpa = _require_real(raw_gpa, name=f"scholarship.tiers[{idx}].min_gpa", lo=0.0, hi=4.0)
        min_conduct = _require_int_range(
            raw_conduct,
            name=f"scholarship.tiers[{idx}].min_conduct",
            lo=0,
            hi=100,
        )
        tiers.append(ScholarshipTier(label=clean_label, min_gpa=min_gpa, min_conduct=min_conduct))

    tiers.sort(key=lambda t: (t.min_gpa, t.min_conduct), reverse=True)
    for higher, lower in zip(tiers, tiers[1:], strict=False):
        if lower.min_conduct > higher.min_conduct:
            raise ValueError(
                f"{context}: thứ tự ngưỡng điểm rèn luyện giữa '{higher.label}' và "
                f"'{lower.label}' không đơn điệu."
            )
    if require_non_empty and not tiers:
        raise ValueError(f"{context}: bảng 'scholarship.tiers' không được rỗng.")
    return tiers


def _validate_conduct_classification(
    raw_cls: object,
    *,
    context: str,
    require_floor: bool,
    expect_mapping: bool,
) -> list[tuple[int, str]]:
    if isinstance(raw_cls, (str, bytes)) or not isinstance(raw_cls, Sequence):
        raise ValueError(f"{context}: 'scholarship.conduct_classification' phải là danh sách.")
    classification: list[tuple[int, str]] = []
    seen_min_scores: set[int] = set()
    seen_labels: set[str] = set()
    for idx, entry in enumerate(raw_cls, start=1):
        if expect_mapping:
            if not isinstance(entry, Mapping):
                raise ValueError(
                    f"{context}: scholarship.conduct_classification[{idx}] phải là đối tượng YAML."
                )
            raw_min, raw_label = entry.get("min_score"), entry.get("label")
        else:
            if (
                not isinstance(entry, Sequence)
                or isinstance(entry, (str, bytes))
                or len(entry) != 2
            ):
                raise ValueError(
                    f"{context}: scholarship.conduct_classification[{idx}] "
                    "phải là cặp (min_score, label)."
                )
            raw_min, raw_label = entry[0], entry[1]
        min_score = _require_int_range(
            raw_min,
            name=f"scholarship.conduct_classification[{idx}].min_score",
            lo=0,
            hi=100,
        )
        if not isinstance(raw_label, str) or not raw_label.strip():
            raise ValueError(
                f"{context}: scholarship.conduct_classification[{idx}].label không hợp lệ."
            )
        clean_label = unicodedata.normalize("NFC", raw_label.strip())
        label_key = _normalize_text_key(clean_label)
        if min_score in seen_min_scores:
            raise ValueError(
                f"{context}: trùng ngưỡng min_score={min_score} "
                "trong scholarship.conduct_classification."
            )
        if label_key in seen_labels:
            raise ValueError(
                f"{context}: trùng nhãn '{clean_label}' trong scholarship.conduct_classification."
            )
        seen_min_scores.add(min_score)
        seen_labels.add(label_key)
        classification.append((min_score, clean_label))
    classification.sort(key=lambda item: item[0], reverse=True)
    if require_floor and (not classification or classification[-1][0] > 0):
        raise ValueError(
            f"{context}: bảng 'scholarship.conduct_classification' phải bao phủ tới ngưỡng 0."
        )
    return classification


def _parse_scholarship_section(
    raw: Mapping[str, object],
    *,
    context: str,
) -> ScholarshipRules | None:
    raw_top_verified = raw.get("scholarship_verified")
    if raw_top_verified is not None and not isinstance(raw_top_verified, bool):
        raise ValueError(f"{context}: 'scholarship_verified' phải là boolean.")

    raw_sch = raw.get("scholarship")
    if raw_sch is None:
        if raw_top_verified is None:
            return None
        if raw_top_verified is True:
            raise ValueError(
                f"{context}: 'scholarship_verified: true' nhưng thiếu mục 'scholarship'."
            )
        return ScholarshipRules(
            source_doc_id=UNVERIFIED_SENTINEL,
            article=UNVERIFIED_SENTINEL,
            cohort_applicable=UNVERIFIED_SENTINEL,
            verified=False,
            min_semester_credits=0,
            tiers=[],
        )

    if not isinstance(raw_sch, Mapping):
        raise ValueError(f"{context}: mục 'scholarship' phải là đối tượng YAML.")

    source_doc_id = raw_sch.get("source_doc_id")
    article = raw_sch.get("article")
    cohort_applicable = raw_sch.get("cohort_applicable")
    raw_conduct_doc = raw_sch.get("conduct_source_doc_id")
    raw_inner_verified = raw_sch.get("verified")

    if not isinstance(source_doc_id, str) or not source_doc_id.strip():
        raise ValueError(f"{context}: thiếu 'scholarship.source_doc_id' hợp lệ.")
    if not isinstance(article, str) or not article.strip():
        raise ValueError(f"{context}: thiếu 'scholarship.article' hợp lệ.")
    if not isinstance(cohort_applicable, str) or not cohort_applicable.strip():
        raise ValueError(f"{context}: thiếu 'scholarship.cohort_applicable' hợp lệ.")
    if raw_conduct_doc is not None and (
        not isinstance(raw_conduct_doc, str) or not raw_conduct_doc.strip()
    ):
        raise ValueError(f"{context}: 'scholarship.conduct_source_doc_id' phải là chuỗi khác rỗng.")

    if raw_inner_verified is not None and not isinstance(raw_inner_verified, bool):
        raise ValueError(f"{context}: 'scholarship.verified' phải là boolean.")
    if (
        raw_inner_verified is not None
        and raw_top_verified is not None
        and raw_inner_verified != raw_top_verified
    ):
        raise ValueError(
            f"{context}: 'scholarship_verified' ({raw_top_verified}) mâu thuẫn với "
            f"'scholarship.verified' ({raw_inner_verified})."
        )
    if raw_inner_verified is not None:
        verified = raw_inner_verified
    elif raw_top_verified is not None:
        verified = raw_top_verified
    else:
        raise ValueError(f"{context}: thiếu 'scholarship.verified' (boolean).")

    sentinel_values = [source_doc_id, article, cohort_applicable]
    if raw_conduct_doc is not None:
        sentinel_values.append(raw_conduct_doc)
    has_sentinel = any(_is_sentinel(val) for val in sentinel_values)
    require_complete = verified and not has_sentinel

    min_credits = _require_int_range(
        raw_sch.get("min_semester_credits"),
        name="scholarship.min_semester_credits",
        lo=1 if require_complete else 0,
    )
    raw_min_s10 = raw_sch.get("min_course_score10")
    min_course_score10 = (
        _require_real(raw_min_s10, name="scholarship.min_course_score10", lo=0.0, hi=10.0)
        if raw_min_s10 is not None
        else None
    )
    raw_min_p4 = raw_sch.get("min_course_point4")
    min_course_point4 = (
        _require_real(raw_min_p4, name="scholarship.min_course_point4", lo=0.0, hi=4.0)
        if raw_min_p4 is not None
        else None
    )
    tiers = _validate_scholarship_tiers(
        raw_sch.get("tiers"),
        context=context,
        require_non_empty=require_complete,
        expect_mapping=True,
    )
    raw_conduct_cls = raw_sch.get("conduct_classification")
    conduct_classification = (
        _validate_conduct_classification(
            raw_conduct_cls,
            context=context,
            require_floor=require_complete,
            expect_mapping=True,
        )
        if raw_conduct_cls is not None
        else None
    )

    return ScholarshipRules(
        source_doc_id=unicodedata.normalize("NFC", source_doc_id.strip()),
        conduct_source_doc_id=(
            unicodedata.normalize("NFC", raw_conduct_doc.strip())
            if raw_conduct_doc is not None
            else None
        ),
        article=unicodedata.normalize("NFC", article.strip()),
        cohort_applicable=unicodedata.normalize("NFC", cohort_applicable.strip()),
        verified=verified,
        min_semester_credits=min_credits,
        min_course_score10=min_course_score10,
        min_course_point4=min_course_point4,
        tiers=tiers,
        conduct_classification=conduct_classification,
    )


def ensure_rules_verified(rules: GradingRules) -> None:
    """Ensure ``rules`` is verified, backed by concrete metadata, and structurally valid."""
    if not isinstance(rules, GradingRules):
        raise ValueError("rules phải là đối tượng GradingRules hợp lệ.")
    if not isinstance(rules.verified, bool) or not rules.verified:
        raise RuleNotVerifiedError(
            "Chưa có quy định tính điểm được xác minh trong tài liệu đã đối chiếu."
        )
    for field_name, value in (
        ("source_doc_id", rules.source_doc_id),
        ("article", rules.article),
        ("cohort_applicable", rules.cohort_applicable),
    ):
        if not isinstance(value, str) or not value.strip() or _is_sentinel(value):
            raise RuleNotVerifiedError(
                f"Quy tắc tính điểm chưa có nguồn xác minh hợp lệ cho trường '{field_name}'."
            )
    if not rules.bands:
        raise RuleNotVerifiedError("Quy tắc tính điểm không có bảng quy đổi thang điểm.")
    if not rules.classification:
        raise RuleNotVerifiedError("Quy tắc tính điểm không có bảng xếp loại học lực.")
    if rules.retake_policy not in ("highest", "latest"):
        raise ValueError(f"retake_policy không hợp lệ: {rules.retake_policy!r}.")

    _validate_bands(
        rules.bands,
        context="GradingRules",
        require_floor=True,
        expect_mapping=False,
    )
    _validate_classification(
        rules.classification,
        context="GradingRules",
        require_floor=True,
        expect_mapping=False,
    )
    _validate_excluded_categories(rules.excluded_categories, context="GradingRules")


def ensure_scholarship_verified(rules: GradingRules) -> ScholarshipRules:
    """Ensure ``rules.scholarship`` is present, verified, backed by sources, and valid."""
    if not isinstance(rules, GradingRules):
        raise ValueError("rules phải là đối tượng GradingRules hợp lệ.")
    sch = rules.scholarship
    if sch is None:
        raise RuleNotVerifiedError(
            "Chưa có quy định học bổng được xác minh trong tài liệu đã đối chiếu."
        )
    if not isinstance(sch, ScholarshipRules):
        raise ValueError("rules.scholarship phải là đối tượng ScholarshipRules hợp lệ.")
    if not isinstance(sch.verified, bool) or not sch.verified:
        raise RuleNotVerifiedError(
            "Chưa có quy định học bổng được xác minh trong tài liệu đã đối chiếu."
        )
    for field_name, value in (
        ("source_doc_id", sch.source_doc_id),
        ("article", sch.article),
        ("cohort_applicable", sch.cohort_applicable),
    ):
        if not isinstance(value, str) or not value.strip() or _is_sentinel(value):
            raise RuleNotVerifiedError(
                f"Quy tắc học bổng chưa có nguồn xác minh hợp lệ cho trường '{field_name}'."
            )
    if sch.conduct_source_doc_id is not None:
        if (
            not isinstance(sch.conduct_source_doc_id, str)
            or not sch.conduct_source_doc_id.strip()
            or _is_sentinel(sch.conduct_source_doc_id)
        ):
            raise RuleNotVerifiedError(
                "Quy tắc học bổng chưa có nguồn xác minh hợp lệ cho trường "
                "'conduct_source_doc_id'."
            )
    if sch.conduct_classification is not None and sch.conduct_source_doc_id is None:
        raise RuleNotVerifiedError(
            "Quy tắc học bổng có bảng xếp loại điểm rèn luyện nhưng thiếu "
            "'conduct_source_doc_id' xác minh."
        )
    if not sch.tiers:
        raise RuleNotVerifiedError("Quy tắc học bổng không có bảng mức xếp loại.")

    _require_int_range(sch.min_semester_credits, name="scholarship.min_semester_credits", lo=1)
    if sch.min_course_score10 is not None:
        _require_real(
            sch.min_course_score10, name="scholarship.min_course_score10", lo=0.0, hi=10.0
        )
    if sch.min_course_point4 is not None:
        _require_real(sch.min_course_point4, name="scholarship.min_course_point4", lo=0.0, hi=4.0)
    _validate_scholarship_tiers(
        sch.tiers,
        context="ScholarshipRules",
        require_non_empty=True,
        expect_mapping=False,
    )
    if sch.conduct_classification is not None:
        _validate_conduct_classification(
            sch.conduct_classification,
            context="ScholarshipRules",
            require_floor=True,
            expect_mapping=False,
        )
    return sch


def load_rules(path: Path | str | None = None) -> GradingRules:
    """Load and validate ``GradingRules`` (including optional scholarship rules) from YAML."""
    target = Path(path) if path is not None else DEFAULT_GRADING_RULES_PATH
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ValueError(f"Không thể đọc tệp quy chế {target}: {exc}") from exc

    if not isinstance(raw, Mapping):
        raise ValueError(f"Tệp quy chế {target} phải là đối tượng YAML.")

    source_doc_id = raw.get("source_doc_id")
    article = raw.get("article")
    cohort_applicable = raw.get("cohort_applicable")
    verified = raw.get("verified")
    retake_policy = raw.get("retake_policy")

    if not isinstance(source_doc_id, str) or not source_doc_id.strip():
        raise ValueError(f"{target}: thiếu 'source_doc_id' hợp lệ.")
    if not isinstance(article, str) or not article.strip():
        raise ValueError(f"{target}: thiếu 'article' hợp lệ.")
    if not isinstance(cohort_applicable, str) or not cohort_applicable.strip():
        raise ValueError(f"{target}: thiếu 'cohort_applicable' hợp lệ.")
    if not isinstance(verified, bool):
        raise ValueError(f"{target}: 'verified' phải là boolean.")
    if retake_policy not in ("highest", "latest"):
        raise ValueError(
            f"{target}: 'retake_policy' phải là 'highest' hoặc 'latest', nhận {retake_policy!r}."
        )

    has_unverified_sentinel = any(
        _is_sentinel(val) for val in (source_doc_id, article, cohort_applicable)
    )
    require_floor = verified and not has_unverified_sentinel
    bands = _validate_bands(
        raw.get("bands"),
        context=str(target),
        require_floor=require_floor,
        expect_mapping=True,
    )
    classification = _validate_classification(
        raw.get("classification"),
        context=str(target),
        require_floor=require_floor,
        expect_mapping=True,
    )
    excluded_categories = _validate_excluded_categories(
        raw.get("excluded_categories"),
        context=str(target),
    )
    scholarship = _parse_scholarship_section(raw, context=str(target))

    return GradingRules(
        source_doc_id=unicodedata.normalize("NFC", source_doc_id.strip()),
        article=unicodedata.normalize("NFC", article.strip()),
        cohort_applicable=unicodedata.normalize("NFC", cohort_applicable.strip()),
        verified=verified,
        bands=bands,
        classification=classification,
        excluded_categories=excluded_categories,
        retake_policy=retake_policy,
        scholarship=scholarship,
    )
