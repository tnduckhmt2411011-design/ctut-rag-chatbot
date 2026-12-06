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


def _require_real(value: object, *, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} phải là số thực hữu hạn, nhận {value!r}.")
    num = float(value)
    if num < lo or num > hi:
        raise ValueError(f"{name} phải nằm trong [{lo}, {hi}], nhận {num!r}.")
    return 0.0 if num == 0.0 else num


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


def load_rules(path: Path | str | None = None) -> GradingRules:
    """Load and validate ``GradingRules`` from a YAML file without fabricating defaults."""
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

    return GradingRules(
        source_doc_id=unicodedata.normalize("NFC", source_doc_id.strip()),
        article=unicodedata.normalize("NFC", article.strip()),
        cohort_applicable=unicodedata.normalize("NFC", cohort_applicable.strip()),
        verified=verified,
        bands=bands,
        classification=classification,
        excluded_categories=excluded_categories,
        retake_policy=retake_policy,
    )
