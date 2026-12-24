from pathlib import Path

import pytest

from ctut_rag.ingest.manifest import load_manifest
from ctut_rag.tools.gpa import InvalidInputError
from ctut_rag.tools.rules import (
    Band,
    GradingRules,
    RuleNotVerifiedError,
    ScholarshipRules,
    ScholarshipTier,
    load_rules,
)
from ctut_rag.tools.scholarship import ScholarshipResult, check_scholarship


def _synthetic_rules(*, scholarship: ScholarshipRules | None = None) -> GradingRules:
    """Synthetic grading & scholarship rules strictly for deterministic unit tests."""
    default_scholarship = ScholarshipRules(
        source_doc_id="synthetic-scholarship-doc",
        conduct_source_doc_id="synthetic-conduct-doc",
        article="Điều test học bổng",
        cohort_applicable="Fixture khóa test",
        verified=True,
        min_semester_credits=12,
        min_course_score10=5.0,
        min_course_point4=1.5,
        tiers=[
            ScholarshipTier(label="Xuất sắc", min_gpa=3.60, min_conduct=90),
            ScholarshipTier(label="Giỏi", min_gpa=3.20, min_conduct=80),
            ScholarshipTier(label="Khá", min_gpa=2.50, min_conduct=65),
        ],
    )
    return GradingRules(
        source_doc_id="synthetic-grading-doc",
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
        retake_policy="highest",
        scholarship=scholarship if scholarship is not None else default_scholarship,
    )


def test_scholarship_tier_by_gpa_and_conduct() -> None:
    rules = _synthetic_rules()

    # Exact Xuất sắc boundary
    r_xs = check_scholarship(3.60, 90, 12, rules)
    assert isinstance(r_xs, ScholarshipResult)
    assert r_xs.eligible is True
    assert r_xs.tier == "Xuất sắc"
    assert r_xs.reasons == []

    # GPA Xuất sắc + ĐRL Tốt (85) -> Giỏi
    r_gioi_down = check_scholarship(3.85, 85, 15, rules)
    assert r_gioi_down.eligible is True
    assert r_gioi_down.tier == "Giỏi"

    # GPA Giỏi (3.20) + ĐRL Xuất sắc (95) -> Giỏi
    r_gioi_exact = check_scholarship(3.20, 95, 15, rules)
    assert r_gioi_exact.eligible is True
    assert r_gioi_exact.tier == "Giỏi"

    # GPA Xuất sắc (3.68) + ĐRL Khá (76) -> Khá
    r_kha_down = check_scholarship(3.68, 76, 14, rules)
    assert r_kha_down.eligible is True
    assert r_kha_down.tier == "Khá"

    # GPA Khá (2.50) + ĐRL Khá (65) -> Khá
    r_kha_exact = check_scholarship(2.50, 65, 12, rules)
    assert r_kha_exact.eligible is True
    assert r_kha_exact.tier == "Khá"

    # 2-decimal HALF_UP rounding on GPA boundary: 3.595 -> 3.60 -> Xuất sắc
    r_round = check_scholarship(3.595, 90, 15, rules)
    assert r_round.eligible is True
    assert r_round.tier == "Xuất sắc"


def test_scholarship_ineligible_lists_reasons() -> None:
    rules = _synthetic_rules()

    # Multiple failing criteria simultaneously -> all reasons must be listed
    multi_fail = check_scholarship(2.10, 58, 9, rules)
    assert multi_fail.eligible is False
    assert multi_fail.tier is None
    assert len(multi_fail.reasons) == 3
    joined = " ".join(multi_fail.reasons).lower()
    assert "tín chỉ" in joined
    assert "trung bình" in joined or "gpa" in joined
    assert "rèn luyện" in joined
    # Privacy: raw student inputs must never be echoed into reasons
    assert "2.10" not in joined and "58" not in joined and " 9 " not in joined

    # Failing single course score below 5.0 (QĐ 447 Điều 2 khoản 1)
    low_course = check_scholarship(3.40, 90, 16, rules, min_course_score10=4.2)
    assert low_course.eligible is False
    assert low_course.tier is None
    assert len(low_course.reasons) == 1
    assert "5.0" in low_course.reasons[0]
    assert "4.2" not in low_course.reasons[0]

    # Failing single course point4 below 1.5
    low_point4 = check_scholarship(3.40, 90, 16, rules, min_course_point4=1.0)
    assert low_point4.eligible is False
    assert low_point4.tier is None
    assert len(low_point4.reasons) == 1
    assert "1.5" in low_point4.reasons[0]

    # Simultaneous score10 < 5.0 and point4 < 1.5 merges into one QĐ 447 reason
    both_low = check_scholarship(
        3.40, 90, 16, rules, min_course_score10=4.2, min_course_point4=1.0
    )
    assert both_low.eligible is False
    assert len(both_low.reasons) == 1
    assert "5.0" in both_low.reasons[0] and "1.5" in both_low.reasons[0]

    # Exact comparison without rounding 1.499 -> 1.50 or 4.99 -> 5.0
    assert check_scholarship(3.80, 95, 15, rules, min_course_point4=1.499).eligible is False
    assert check_scholarship(3.80, 95, 15, rules, min_course_point4=1.495).eligible is False
    assert check_scholarship(3.80, 95, 15, rules, min_course_score10=4.99).eligible is False

    # Custom 2-decimal threshold preserves exact precision (1.75 not 1.8)
    base_sch = rules.scholarship
    assert base_sch is not None
    custom_rules = _synthetic_rules(
        scholarship=ScholarshipRules(
            source_doc_id=base_sch.source_doc_id,
            conduct_source_doc_id=base_sch.conduct_source_doc_id,
            article=base_sch.article,
            cohort_applicable=base_sch.cohort_applicable,
            verified=True,
            min_semester_credits=12,
            min_course_score10=5.0,
            min_course_point4=1.75,
            tiers=base_sch.tiers,
        )
    )
    res_p4_custom = check_scholarship(3.60, 90, 15, custom_rules, min_course_point4=1.60)
    assert res_p4_custom.eligible is False
    assert "1.75" in res_p4_custom.reasons[0]

    # Disciplinary action
    disciplined = check_scholarship(3.80, 92, 16, rules, has_disciplinary_action=True)
    assert disciplined.eligible is False
    assert disciplined.tier is None
    assert any("kỷ luật" in r.lower() for r in disciplined.reasons)


def test_scholarship_unverified_raises_error(tmp_path: Path) -> None:
    # Case 1: GradingRules with scholarship=None
    base = _synthetic_rules()
    no_sch = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
        scholarship=None,
    )
    with pytest.raises(RuleNotVerifiedError):
        check_scholarship(3.5, 85, 15, no_sch)

    # Case 2: YAML with scholarship_verified: false (plan Step 1 convention)
    unverified_yaml = tmp_path / "unverified_sch.yaml"
    unverified_yaml.write_text(
        "\n".join(
            [
                'source_doc_id: "doc-1"',
                'article: "Điều 8"',
                'cohort_applicable: "K2025"',
                "verified: true",
                "bands:",
                '  - {min_score: 0.0, letter: "F", point4: 0.0}',
                "classification:",
                '  - {min_gpa: 0.0, label: "Kém"}',
                "excluded_categories: []",
                'retake_policy: "highest"',
                "scholarship_verified: false",
                "scholarship:",
                '  source_doc_id: "chưa có trong tài liệu"',
                '  article: "chưa có trong tài liệu"',
                '  cohort_applicable: "chưa có trong tài liệu"',
                "  min_semester_credits: 0",
                "  tiers: []",
            ]
        ),
        encoding="utf-8",
    )
    rules_unverified = load_rules(unverified_yaml)
    assert rules_unverified.scholarship is not None
    assert rules_unverified.scholarship.verified is False
    with pytest.raises(RuleNotVerifiedError):
        check_scholarship(3.5, 85, 15, rules_unverified)

    # Case 3: YAML claiming verified: true while source_doc_id is sentinel
    sentinel_yaml = tmp_path / "sentinel_sch.yaml"
    sentinel_yaml.write_text(
        "\n".join(
            [
                'source_doc_id: "doc-1"',
                'article: "Điều 8"',
                'cohort_applicable: "K2025"',
                "verified: true",
                "bands:",
                '  - {min_score: 0.0, letter: "F", point4: 0.0}',
                "classification:",
                '  - {min_gpa: 0.0, label: "Kém"}',
                "excluded_categories: []",
                'retake_policy: "highest"',
                "scholarship:",
                '  source_doc_id: "chưa có trong tài liệu"',
                '  article: "Điều 2"',
                '  cohort_applicable: "K2025"',
                "  verified: true",
                "  min_semester_credits: 12",
                "  tiers:",
                '    - {label: "Khá", min_gpa: 2.5, min_conduct: 65}',
            ]
        ),
        encoding="utf-8",
    )
    rules_sentinel = load_rules(sentinel_yaml)
    with pytest.raises(RuleNotVerifiedError):
        check_scholarship(3.5, 85, 15, rules_sentinel)


def test_scholarship_invalid_input_rejected_without_echoing_scores() -> None:
    rules = _synthetic_rules()

    for bad_gpa in (-0.1, 4.25, float("nan"), float("inf"), True):
        with pytest.raises(InvalidInputError) as exc:
            check_scholarship(bad_gpa, 85, 15, rules)  # type: ignore[arg-type]
        assert "4.25" not in str(exc.value)

    for bad_conduct in (-5, 105, 85.5, True):
        with pytest.raises(InvalidInputError) as exc:
            check_scholarship(3.5, bad_conduct, 15, rules)  # type: ignore[arg-type]
        assert "105" not in str(exc.value)

    for bad_credits in (-2, 12.5, False):
        with pytest.raises(InvalidInputError) as exc:
            check_scholarship(3.5, 85, bad_credits, rules)  # type: ignore[arg-type]
        assert "-2" not in str(exc.value)

    with pytest.raises(InvalidInputError) as exc_s10:
        check_scholarship(3.5, 85, 15, rules, min_course_score10=11.7)
    assert "11.7" not in str(exc_s10.value)

    with pytest.raises(InvalidInputError) as exc_p4:
        check_scholarship(3.5, 85, 15, rules, min_course_point4=4.8)
    assert "4.8" not in str(exc_p4.value)

    with pytest.raises(InvalidInputError):
        check_scholarship(3.5, 85, 15, rules, has_disciplinary_action="yes")  # type: ignore[arg-type]


def test_official_ctut_scholarship_yaml_verified_against_manifest() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    rules = load_rules(repo_root / "rules" / "grading.yaml")
    manifest_ids = {doc.doc_id for doc in load_manifest(repo_root / "data" / "manifest.csv")}

    assert rules.scholarship is not None
    assert rules.scholarship.verified is True
    assert rules.scholarship.source_doc_id in manifest_ids
    assert rules.scholarship.conduct_source_doc_id in manifest_ids
    assert rules.scholarship.min_semester_credits == 12
    assert rules.scholarship.min_course_score10 == pytest.approx(5.0)
    assert rules.scholarship.min_course_point4 == pytest.approx(1.5)

    # Verify CTUT QĐ 447/2025 + QĐ 342/2025 cases matching official regulations
    assert check_scholarship(3.35, 85, 15, rules) == ScholarshipResult(
        eligible=True, tier="Giỏi", reasons=[]
    )
    assert check_scholarship(3.40, 90, 16, rules, min_course_score10=4.2).eligible is False
    assert check_scholarship(3.70, 92, 10, rules).eligible is False
    assert check_scholarship(3.68, 76, 14, rules) == ScholarshipResult(
        eligible=True, tier="Khá", reasons=[]
    )
    assert rules.scholarship.conduct_classification == [
        (90, "Xuất sắc"),
        (80, "Tốt"),
        (65, "Khá"),
        (50, "Trung bình"),
        (35, "Yếu"),
        (0, "Kém"),
    ]


def test_conduct_classification_yaml_and_manual_validation(tmp_path: Path) -> None:
    from ctut_rag.tools.rules import ensure_scholarship_verified

    def _base_yaml(extra_sch_lines: list[str], *, verified: bool = True) -> str:
        return "\n".join(
            [
                'source_doc_id: "doc-1"',
                'article: "Điều 8"',
                'cohort_applicable: "K2025"',
                "verified: true",
                "bands:",
                '  - {min_score: 0.0, letter: "F", point4: 0.0}',
                "classification:",
                '  - {min_gpa: 0.0, label: "Kém"}',
                "excluded_categories: []",
                'retake_policy: "highest"',
                f"scholarship_verified: {'true' if verified else 'false'}",
                "scholarship:",
                '  source_doc_id: "hb-doc"',
                '  conduct_source_doc_id: "drl-doc"',
                '  article: "Điều 2, Điều 3"',
                '  cohort_applicable: "K2025"',
                f"  min_semester_credits: {12 if verified else 0}",
                "  tiers:" if verified else "  tiers: []",
                *(
                    ['    - {label: "Khá", min_gpa: 2.5, min_conduct: 65}']
                    if verified
                    else []
                ),
                *extra_sch_lines,
            ]
        )

    # Omitted or null conduct_classification -> None (backward compatible)
    omitted_path = tmp_path / "omitted.yaml"
    omitted_path.write_text(_base_yaml([]), encoding="utf-8")
    assert load_rules(omitted_path).scholarship.conduct_classification is None  # type: ignore[union-attr]

    null_path = tmp_path / "null.yaml"
    null_path.write_text(_base_yaml(["  conduct_classification: null"]), encoding="utf-8")
    assert load_rules(null_path).scholarship.conduct_classification is None  # type: ignore[union-attr]

    # scholarship_verified: false with empty [] loads cleanly
    unverified_path = tmp_path / "unverified.yaml"
    unverified_path.write_text(
        _base_yaml(["  conduct_classification: []"], verified=False),
        encoding="utf-8",
    )
    unverified_rules = load_rules(unverified_path)
    assert unverified_rules.scholarship is not None
    assert unverified_rules.scholarship.verified is False
    assert unverified_rules.scholarship.conduct_classification == []

    # Verified YAML rejects malformed conduct_classification with ValueError
    invalid_yaml_blocks = [
        ["  conduct_classification: []"],
        ['  conduct_classification: "invalid"'],
        [
            "  conduct_classification:",
            '    - {min_score: 65, label: "Khá"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: true, label: "Xuất sắc"}',
            '    - {min_score: 0, label: "Kém"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: 80.5, label: "Tốt"}',
            '    - {min_score: 0, label: "Kém"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: -1, label: "Âm"}',
            '    - {min_score: 0, label: "Kém"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: 101, label: "Vượt"}',
            '    - {min_score: 0, label: "Kém"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: 90, label: "Xuất sắc"}',
            '    - {min_score: 90, label: "Tốt"}',
            '    - {min_score: 0, label: "Kém"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: 90, label: "Khá"}',
            '    - {min_score: 0, label: "  kha\u0301  "}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: 90, label: "   "}',
            '    - {min_score: 0, label: "Kém"}',
        ],
        [
            "  conduct_classification:",
            '    - {min_score: 90, label: 123}',
            '    - {min_score: 0, label: "Kém"}',
        ],
    ]
    for idx, block in enumerate(invalid_yaml_blocks):
        bad_path = tmp_path / f"bad_conduct_{idx}.yaml"
        bad_path.write_text(_base_yaml(block), encoding="utf-8")
        with pytest.raises(ValueError):
            load_rules(bad_path)

    # Manual ScholarshipRules: RuleNotVerifiedError precedes structural ValueError
    no_doc_rules = _synthetic_rules(
        scholarship=ScholarshipRules(
            source_doc_id="synthetic-hb",
            conduct_source_doc_id=None,
            article="Điều 2, Điều 3",
            cohort_applicable="Fixture khóa test",
            verified=True,
            min_semester_credits=0,
            tiers=[ScholarshipTier(label="Khá", min_gpa=2.5, min_conduct=65)],
            conduct_classification=[(90, "Xuất sắc"), (0, "Kém")],
        )
    )
    with pytest.raises(RuleNotVerifiedError):
        ensure_scholarship_verified(no_doc_rules)

    sentinel_doc_rules = _synthetic_rules(
        scholarship=ScholarshipRules(
            source_doc_id="synthetic-hb",
            conduct_source_doc_id="chưa có trong tài liệu",
            article="Điều 2, Điều 3",
            cohort_applicable="Fixture khóa test",
            verified=True,
            min_semester_credits=12,
            tiers=[ScholarshipTier(label="Khá", min_gpa=2.5, min_conduct=65)],
            conduct_classification=[(90, "Xuất sắc"), (0, "Kém")],
        )
    )
    with pytest.raises(RuleNotVerifiedError):
        ensure_scholarship_verified(sentinel_doc_rules)

    # Manual ScholarshipRules with valid conduct_source_doc_id rejects malformed entries
    bad_manual_tables: list[object] = [
        [],
        [(65, "Khá")],
        ["90"],
        [{"min_score": 0, "label": "Kém"}],
        [(90, "Xuất sắc"), (90, "Tốt"), (0, "Kém")],
        [(90, "Khá"), (0, "khá")],
        [(True, "A"), (0, "Kém")],
        [(80.5, "Tốt"), (0, "Kém")],
    ]
    for bad_table in bad_manual_tables:
        bad_manual_rules = _synthetic_rules(
            scholarship=ScholarshipRules(
                source_doc_id="synthetic-hb",
                conduct_source_doc_id="synthetic-drl",
                article="Điều 2, Điều 3",
                cohort_applicable="Fixture khóa test",
                verified=True,
                min_semester_credits=12,
                tiers=[ScholarshipTier(label="Khá", min_gpa=2.5, min_conduct=65)],
                conduct_classification=bad_table,  # type: ignore[arg-type]
            )
        )
        with pytest.raises(ValueError):
            ensure_scholarship_verified(bad_manual_rules)
