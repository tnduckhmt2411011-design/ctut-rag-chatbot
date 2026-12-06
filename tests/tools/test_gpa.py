import math
from pathlib import Path

import pytest

from ctut_rag.ingest.manifest import load_manifest
from ctut_rag.tools.gpa import (
    Course,
    GpaResult,
    InvalidInputError,
    compute_gpa,
    score_to_grade,
)
from ctut_rag.tools.rules import (
    Band,
    GradingRules,
    RuleNotVerifiedError,
    ensure_rules_verified,
    load_rules,
)


def _synthetic_rules(*, retake_policy: str = "highest") -> GradingRules:
    """Synthetic grading rules fixture strictly for deterministic math tests."""
    return GradingRules(
        source_doc_id="synthetic-fixture",
        article="Điều test",
        cohort_applicable="Fixture khóa test",
        verified=True,
        bands=[
            Band(min_score=9.0, letter="A", point4=4.0),
            Band(min_score=8.0, letter="B+", point4=3.5),
            Band(min_score=7.0, letter="B", point4=3.0),
            Band(min_score=5.5, letter="C", point4=2.0),
            Band(min_score=4.0, letter="D", point4=1.0),
            Band(min_score=0.0, letter="F", point4=0.0),
        ],
        classification=[
            (3.60, "Xuất sắc"),
            (3.20, "Giỏi"),
            (2.50, "Khá"),
            (2.00, "Trung bình"),
            (1.00, "Yếu"),
            (0.00, "Kém"),
        ],
        excluded_categories=["condition", "gdtc", "gdqp"],
        retake_policy=retake_policy,  # type: ignore[arg-type]
    )


def test_score_to_grade_boundaries() -> None:
    rules = _synthetic_rules()
    assert score_to_grade(10.0, rules) == ("A", 4.0)
    assert score_to_grade(9.0, rules) == ("A", 4.0)
    assert score_to_grade(8.94, rules) == ("B+", 3.5)
    # 1-decimal half-up rounding: 8.95 -> 9.0 -> A
    assert score_to_grade(8.95, rules) == ("A", 4.0)
    assert score_to_grade(8.0, rules) == ("B+", 3.5)
    assert score_to_grade(4.0, rules) == ("D", 1.0)
    assert score_to_grade(3.94, rules) == ("F", 0.0)
    assert score_to_grade(0.0, rules) == ("F", 0.0)

    for bad in (-0.1, 10.1, float("nan"), float("inf"), True):
        with pytest.raises(InvalidInputError):
            score_to_grade(bad, rules)  # type: ignore[arg-type]


def test_gpa_weighted_by_credits() -> None:
    rules = _synthetic_rules()
    courses = [
        Course(name="Giải tích 1", credits=4, score10=9.2),  # A -> 4.0 * 4 = 16.0
        Course(name="Lập trình C", credits=3, score10=7.5),  # B -> 3.0 * 3 = 9.0
        Course(name="Kinh tế vi mô", credits=2, score10=5.8),  # C -> 2.0 * 2 = 4.0
    ]
    # Total = 29.0 / 9 = 3.2222... -> 3.22 (Giỏi)
    result = compute_gpa(courses, rules)
    assert isinstance(result, GpaResult)
    assert result.total_credits == 9
    assert result.gpa4 == pytest.approx(3.22)
    assert result.classification == "Giỏi"
    assert len(result.breakdown) == 3
    assert all(item["counted"] is True for item in result.breakdown)


def test_condition_courses_excluded() -> None:
    rules = _synthetic_rules()
    courses = [
        Course(name="Cơ sở dữ liệu", credits=3, score10=9.1),  # 4.0 * 3 = 12.0
        Course(name="Giáo dục thể chất 1", credits=1, score10=6.0, category="condition"),
        Course(name="GDQP-AN", credits=4, score10=7.0, category="gdqp"),
    ]
    result = compute_gpa(courses, rules)
    assert result.total_credits == 3
    assert result.gpa4 == pytest.approx(4.0)
    assert result.classification == "Xuất sắc"
    # Excluded condition courses still appear in breakdown with counted=False
    assert len(result.breakdown) == 3
    by_name = {item["name"]: item for item in result.breakdown}
    assert by_name["Cơ sở dữ liệu"]["counted"] is True
    assert by_name["Giáo dục thể chất 1"]["counted"] is False
    assert by_name["GDQP-AN"]["counted"] is False

    # All-excluded list must raise InvalidInputError (no ZeroDivisionError)
    with pytest.raises(InvalidInputError, match="học phần"):
        compute_gpa(
            [Course(name="GDTC 1", credits=1, score10=8.0, category="condition")],
            rules,
        )


def test_retake_highest_policy() -> None:
    rules = _synthetic_rules(retake_policy="highest")
    courses = [
        Course(name="Toán rời rạc", credits=3, score10=8.2, attempt=1),  # B+ (3.5)
        Course(name="Toán rời rạc", credits=3, score10=7.1, attempt=2),  # B (3.0) - lower retake
        Course(name="Mạng máy tính", credits=3, score10=9.0, attempt=1),  # A (4.0)
    ]
    # Highest picks attempt 1 (3.5) + Mạng (4.0) => (3.5*3 + 4.0*3)/6 = 3.75
    result = compute_gpa(courses, rules)
    assert result.total_credits == 6
    assert result.gpa4 == pytest.approx(3.75)
    assert result.classification == "Xuất sắc"
    counted = [item for item in result.breakdown if item["counted"]]
    superseded = [item for item in result.breakdown if not item["counted"]]
    assert len(counted) == 2
    assert len(superseded) == 1
    assert superseded[0]["name"] == "Toán rời rạc"
    assert superseded[0]["attempt"] == 2


def test_retake_latest_policy() -> None:
    rules = _synthetic_rules(retake_policy="latest")
    courses = [
        Course(name="Toán rời rạc", credits=3, score10=8.2, attempt=1),  # B+ (3.5)
        Course(name="Toán rời rạc", credits=3, score10=7.1, attempt=2),  # B (3.0) - latest wins
        Course(name="Mạng máy tính", credits=3, score10=9.0, attempt=1),  # A (4.0)
    ]
    # Latest picks attempt 2 (3.0) + Mạng (4.0) => (3.0*3 + 4.0*3)/6 = 3.50
    result = compute_gpa(courses, rules)
    assert result.total_credits == 6
    assert result.gpa4 == pytest.approx(3.50)
    assert result.classification == "Giỏi"
    superseded = [item for item in result.breakdown if not item["counted"]]
    assert len(superseded) == 1
    assert superseded[0]["attempt"] == 1


def test_unverified_rule_raises_error(tmp_path: Path) -> None:
    unverified_flag_yaml = tmp_path / "unverified.yaml"
    unverified_flag_yaml.write_text(
        "\n".join(
            [
                'source_doc_id: "chưa có trong tài liệu"',
                'article: "chưa có trong tài liệu"',
                'cohort_applicable: "chưa có trong tài liệu"',
                "verified: false",
                "bands: []",
                "classification: []",
                "excluded_categories: []",
                'retake_policy: "highest"',
            ]
        ),
        encoding="utf-8",
    )
    rules_false = load_rules(unverified_flag_yaml)
    assert rules_false.verified is False
    with pytest.raises(RuleNotVerifiedError):
        score_to_grade(8.0, rules_false)
    with pytest.raises(RuleNotVerifiedError):
        compute_gpa([Course(name="Môn A", credits=3, score10=8.0)], rules_false)

    # Even if YAML claims verified: true, "chưa có trong tài liệu" in source_doc_id must raise
    fake_verified_yaml = tmp_path / "fake_verified.yaml"
    fake_verified_yaml.write_text(
        "\n".join(
            [
                'source_doc_id: "chưa có trong tài liệu"',
                'article: "Điều 1"',
                'cohort_applicable: "K2025"',
                "verified: true",
                "bands:",
                '  - {min_score: 0.0, letter: "F", point4: 0.0}',
                "classification:",
                '  - {min_gpa: 0.0, label: "Kém"}',
                "excluded_categories: []",
                'retake_policy: "highest"',
            ]
        ),
        encoding="utf-8",
    )
    rules_doc_missing = load_rules(fake_verified_yaml)
    with pytest.raises(RuleNotVerifiedError):
        compute_gpa([Course(name="Môn A", credits=3, score10=8.0)], rules_doc_missing)


def test_invalid_input_rejected() -> None:
    rules = _synthetic_rules()

    with pytest.raises(InvalidInputError):
        compute_gpa([], rules)

    with pytest.raises(InvalidInputError, match="Giải tích") as exc_hi:
        compute_gpa([Course(name="Giải tích", credits=3, score10=12.34)], rules)
    # Privacy: raw student score must never be echoed into exception message
    assert "12.34" not in str(exc_hi.value)

    with pytest.raises(InvalidInputError, match="Vật lý") as exc_lo:
        compute_gpa([Course(name="Vật lý", credits=3, score10=-1.5)], rules)
    assert "-1.5" not in str(exc_lo.value)

    with pytest.raises(InvalidInputError, match="Hóa đại cương") as exc_cr:
        compute_gpa([Course(name="Hóa đại cương", credits=0, score10=7.5)], rules)
    assert "nhận 0" not in str(exc_cr.value)

    with pytest.raises(InvalidInputError, match="Tin học"):
        compute_gpa([Course(name="Tin học", credits=True, score10=7.5)], rules)  # type: ignore[arg-type]

    with pytest.raises(InvalidInputError, match="Anh văn"):
        compute_gpa([Course(name="Anh văn", credits=3, score10=7.5, attempt=0)], rules)

    with pytest.raises(InvalidInputError):
        compute_gpa([Course(name="   ", credits=3, score10=7.5)], rules)

    # Non-sequence courses input raises InvalidInputError (not TypeError)
    with pytest.raises(InvalidInputError):
        compute_gpa(123, rules)  # type: ignore[arg-type]
    with pytest.raises(InvalidInputError):
        compute_gpa("invalid", rules)  # type: ignore[arg-type]

    # Conflicting credits across attempts of same course (no raw credit echo)
    with pytest.raises(InvalidInputError, match="Cấu trúc dữ liệu") as exc_conf:
        compute_gpa(
            [
                Course(name="Cấu trúc dữ liệu", credits=3, score10=5.0, attempt=1),
                Course(name="Cấu trúc dữ liệu", credits=4, score10=8.0, attempt=2),
            ],
            rules,
        )
    assert "(3 vs 4)" not in str(exc_conf.value)

    # Duplicate attempt for same course (both normal and condition) rejected
    with pytest.raises(InvalidInputError, match="Toán rời rạc"):
        compute_gpa(
            [
                Course(name="Toán rời rạc", credits=3, score10=6.0, attempt=1),
                Course(name="Toán rời rạc", credits=3, score10=8.0, attempt=1),
            ],
            rules,
        )
    with pytest.raises(InvalidInputError, match="GDTC 1"):
        compute_gpa(
            [
                Course(name="Cơ sở dữ liệu", credits=3, score10=8.0),
                Course(name="GDTC 1", credits=1, score10=7.0, category="condition", attempt=1),
                Course(name="GDTC 1", credits=1, score10=8.0, category="condition", attempt=1),
            ],
            rules,
        )

    # Conflicting normal vs excluded category across attempts rejected
    with pytest.raises(InvalidInputError, match="Thể chất"):
        compute_gpa(
            [
                Course(name="Thể chất", credits=1, score10=7.0, category="normal", attempt=1),
                Course(name="Thể chất", credits=1, score10=8.0, category="condition", attempt=2),
            ],
            rules,
        )


def test_classification_label() -> None:
    rules = _synthetic_rules()
    cases = [
        (9.5, "Xuất sắc"),  # 4.00
        (8.2, "Giỏi"),  # 3.50
        (7.5, "Khá"),  # 3.00
        (6.0, "Trung bình"),  # 2.00
        (4.5, "Yếu"),  # 1.00
        (2.0, "Kém"),  # 0.00
    ]
    for score, expected_label in cases:
        res = compute_gpa([Course(name="Môn kiểm thử", credits=3, score10=score)], rules)
        assert res.classification == expected_label


def test_official_ctut_grading_yaml_verified_against_manifest() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    rules = load_rules(repo_root / "rules" / "grading.yaml")
    manifest_ids = {doc.doc_id for doc in load_manifest(repo_root / "data" / "manifest.csv")}

    assert rules.verified is True
    assert rules.source_doc_id in manifest_ids
    assert "Điều 8" in rules.article and "Điều 9" in rules.article
    assert "2025" in rules.cohort_applicable

    # Official CTUT QĐ 336/2025 Điều 8-9: A+ = 4.0 (>=9.5), A = 3.8 (8.5-9.4), D = 1.0 (4.0-4.9)
    assert score_to_grade(9.5, rules) == ("A+", 4.0)
    assert score_to_grade(9.4, rules) == ("A", 3.8)
    assert score_to_grade(8.5, rules) == ("A", 3.8)
    assert score_to_grade(8.4, rules) == ("B+", 3.5)
    assert score_to_grade(7.0, rules) == ("B", 3.0)
    assert score_to_grade(6.5, rules) == ("C+", 2.5)
    assert score_to_grade(5.5, rules) == ("C", 2.0)
    assert score_to_grade(5.0, rules) == ("D+", 1.5)
    assert score_to_grade(4.0, rules) == ("D", 1.0)
    assert score_to_grade(3.9, rules) == ("F", 0.0)

    # Verify weighted GPA using official CTUT A=3.8 point scale
    res = compute_gpa(
        [
            Course(name="Lập trình Python", credits=3, score10=9.5),  # 4.0 * 3 = 12.0
            Course(name="Cơ sở dữ liệu", credits=3, score10=8.8),  # 3.8 * 3 = 11.4
            Course(name="Giáo dục thể chất", credits=1, score10=7.0, category="gdtc"),
        ],
        rules,
    )
    assert res.total_credits == 6
    assert res.gpa4 == pytest.approx(3.90)  # 23.4 / 6 = 3.90
    assert res.classification == "Xuất sắc"


def test_load_rules_rejects_malformed_yaml_and_half_up_gpa_rounding(tmp_path: Path) -> None:
    # Missing 0.0 band floor on verified rules -> ValueError
    missing_floor = tmp_path / "no_floor.yaml"
    missing_floor.write_text(
        "\n".join(
            [
                'source_doc_id: "doc-1"',
                'article: "Điều 8"',
                'cohort_applicable: "K2025"',
                "verified: true",
                "bands:",
                '  - {min_score: 4.0, letter: "D", point4: 1.0}',
                "classification:",
                '  - {min_gpa: 0.0, label: "Kém"}',
                "excluded_categories: []",
                'retake_policy: "highest"',
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="0.0"):
        load_rules(missing_floor)

    # Invalid retake_policy -> ValueError
    bad_policy = tmp_path / "bad_policy.yaml"
    bad_policy.write_text(
        "\n".join(
            [
                'source_doc_id: "doc-1"',
                'article: "Điều 8"',
                'cohort_applicable: "K2025"',
                "verified: false",
                "bands: []",
                "classification: []",
                "excluded_categories: []",
                'retake_policy: "average"',
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="retake_policy"):
        load_rules(bad_policy)

    # Exact ROUND_HALF_UP GPA rounding (10.5 / 4 = 2.625 -> 2.63, distinct from HALF_EVEN 2.62)
    official = load_rules()
    res = compute_gpa(
        [
            Course(name="Môn 1", credits=3, score10=8.2),  # B+ = 3.5 * 3 = 10.5
            Course(name="Môn 2", credits=1, score10=3.0),  # F  = 0.0 * 1 = 0.0
        ],
        official,
    )
    assert res.gpa4 == pytest.approx(2.63)
    assert res.classification == "Khá"

    # load_rules accepts str path directly
    repo_root = Path(__file__).resolve().parents[2]
    assert load_rules(str(repo_root / "rules" / "grading.yaml")).verified is True


def test_unicode_nfc_nfd_negative_zero_rounding_and_reverse_retake_order() -> None:
    official = load_rules()

    # 1-decimal HALF_UP rounding on official CTUT boundaries + -0.0 normalization
    assert score_to_grade(9.45, official) == ("A+", 4.0)
    assert score_to_grade(8.45, official) == ("A", 3.8)
    assert score_to_grade(3.95, official) == ("D", 1.0)
    neg_zero_res = compute_gpa([Course(name="Môn 0", credits=3, score10=-0.0)], official)
    assert math.copysign(1.0, neg_zero_res.breakdown[0]["score10"]) == 1.0
    assert math.copysign(1.0, neg_zero_res.breakdown[0]["rounded_score10"]) == 1.0

    # NFD vs NFC + extra spaces/casing match as the same retaken course (not double-counted)
    nfc_nfd = compute_gpa(
        [
            Course(name="Toán rời rạc", credits=3, score10=5.2, attempt=1),  # D+ = 1.5
            Course(name="  TOA\u0301N   RƠ\u0300I RA\u0323C ", credits=3, score10=9.5, attempt=2),
        ],
        official,
    )
    assert nfc_nfd.total_credits == 3
    assert nfc_nfd.gpa4 == pytest.approx(4.0)

    # Reverse attempt order under "latest" still picks attempt=2 (even when listed first)
    latest_rules = _synthetic_rules(retake_policy="latest")
    rev_res = compute_gpa(
        [
            Course(name="Giải tích", credits=3, score10=7.2, attempt=2),  # B = 3.0 (latest)
            Course(name="Giải tích", credits=3, score10=9.2, attempt=1),  # A = 4.0 (older)
        ],
        latest_rules,
    )
    assert rev_res.total_credits == 3
    assert rev_res.gpa4 == pytest.approx(3.0)

    # 2-decimal HALF_UP GPA boundary before classification:
    # 719 / 200 = 3.595 -> 3.60 (Xuất sắc) vs 718.7 / 200 = 3.5935 -> 3.59 (Giỏi)
    res_up = compute_gpa(
        [
            Course(name="M1", credits=175, score10=9.5),  # 4.0
            Course(name="M2", credits=5, score10=8.8),  # 3.8
            Course(name="M3", credits=20, score10=2.0),  # 0.0
        ],
        official,
    )
    assert res_up.gpa4 == pytest.approx(3.60)
    assert res_up.classification == "Xuất sắc"

    res_down = compute_gpa(
        [
            Course(name="M1", credits=175, score10=9.5),  # 4.0
            Course(name="M2", credits=4, score10=8.8),  # 3.8
            Course(name="M3", credits=1, score10=8.2),  # 3.5
            Course(name="M4", credits=20, score10=2.0),  # 0.0
        ],
        official,
    )
    assert res_down.gpa4 == pytest.approx(3.59)
    assert res_down.classification == "Giỏi"


def test_manual_invalid_grading_rules_rejected_fail_fast() -> None:
    base = _synthetic_rules()

    # NFD sentinel "chưa có trong tài liệu" must still raise RuleNotVerifiedError
    nfd_sentinel = GradingRules(
        source_doc_id="chưa  co\u0301  trong ta\u0300i liê\u0323u",
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
    )
    with pytest.raises(RuleNotVerifiedError):
        score_to_grade(8.0, nfd_sentinel)

    # NaN / bool / out-of-range in manual Band or classification -> ValueError
    for bad_bands in (
        [Band(min_score=float("nan"), letter="A", point4=4.0)],
        [Band(min_score=0.0, letter="F", point4=True)],  # type: ignore[arg-type]
        [Band(min_score=0.0, letter="F", point4=5.0)],
        [Band(min_score=4.0, letter="D", point4=1.0)],  # missing 0.0 floor
    ):
        bad_rules = GradingRules(
            source_doc_id=base.source_doc_id,
            article=base.article,
            cohort_applicable=base.cohort_applicable,
            verified=True,
            bands=bad_bands,
            classification=base.classification,
            excluded_categories=base.excluded_categories,
            retake_policy="highest",
        )
        with pytest.raises(ValueError):
            score_to_grade(8.0, bad_rules)

    # Missing 0.0 classification floor or bad excluded_categories type -> ValueError
    bad_cls_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=[(2.0, "Trung bình")],
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
    )
    with pytest.raises(ValueError):
        compute_gpa([Course(name="M1", credits=3, score10=8.0)], bad_cls_rules)

    bad_excl_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories="condition",  # type: ignore[arg-type]
        retake_policy="highest",
    )
    with pytest.raises(ValueError):
        compute_gpa([Course(name="M1", credits=3, score10=8.0)], bad_excl_rules)

    # Raw dict entries inside manually constructed GradingRules must fail fast in verify
    with pytest.raises(ValueError):
        ensure_rules_verified(None)  # type: ignore[arg-type]

    dict_band_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=[{"min_score": 0.0, "letter": "F", "point4": 0.0}],  # type: ignore[list-item]
        classification=base.classification,
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
    )
    with pytest.raises(ValueError):
        score_to_grade(8.0, dict_band_rules)

    dict_cls_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=[{"min_gpa": 0.0, "label": "Kém"}],  # type: ignore[list-item]
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
    )
    with pytest.raises(ValueError):
        compute_gpa([Course(name="M1", credits=3, score10=8.0)], dict_cls_rules)
