import pytest

from ctut_rag.llm.base import ToolCall, ToolSpec
from ctut_rag.tools.registry import TOOL_SPECS, run_tool
from ctut_rag.tools.rules import (
    Band,
    GradingRules,
    ScholarshipRules,
    ScholarshipTier,
)


def _synthetic_rules(*, verified: bool = True, scholarship_verified: bool = True) -> GradingRules:
    return GradingRules(
        source_doc_id="synthetic-doc",
        article="Điều test",
        cohort_applicable="Fixture khóa test",
        verified=verified,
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
        excluded_categories=["condition", "gdtc"],
        retake_policy="highest",
        scholarship=ScholarshipRules(
            source_doc_id="synthetic-hb-doc",
            conduct_source_doc_id="synthetic-drl-doc",
            article="Điều 2, Điều 3",
            cohort_applicable="Fixture khóa test",
            verified=scholarship_verified,
            min_semester_credits=12,
            min_course_score10=5.0,
            min_course_point4=1.5,
            tiers=[
                ScholarshipTier(label="Xuất sắc", min_gpa=3.60, min_conduct=90),
                ScholarshipTier(label="Giỏi", min_gpa=3.20, min_conduct=80),
                ScholarshipTier(label="Khá", min_gpa=2.50, min_conduct=65),
            ],
        ),
    )


def test_tool_specs_schema_is_valid_and_portable() -> None:
    assert len(TOOL_SPECS) == 2
    assert all(isinstance(spec, ToolSpec) for spec in TOOL_SPECS)
    by_name = {spec.name: spec for spec in TOOL_SPECS}
    assert set(by_name.keys()) == {"compute_gpa", "check_scholarship"}

    gpa_params = by_name["compute_gpa"].parameters
    assert gpa_params["type"] == "object"
    assert "courses" in gpa_params["properties"]
    assert gpa_params["required"] == ["courses"]

    sch_params = by_name["check_scholarship"].parameters
    assert sch_params["type"] == "object"
    assert {"gpa4", "conduct_score", "semester_credits"} <= set(sch_params["required"])


def test_run_tool_compute_gpa_and_check_scholarship_success() -> None:
    rules = _synthetic_rules()

    gpa_out = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={
                "courses": [
                    {"name": "Giải tích", "credits": 3, "score10": 9.2},
                    {"name": "Lập trình", "credits": 3.0, "score10": 7.5},
                    {"name": "GDTC", "credits": 1, "score10": 8.0, "category": "gdtc"},
                ]
            },
        ),
        rules,
    )
    assert "error" not in gpa_out
    assert gpa_out["gpa4"] == pytest.approx(3.50)
    assert gpa_out["total_credits"] == 6
    assert gpa_out["classification"] == "Giỏi"
    assert len(gpa_out["breakdown"]) == 3

    sch_out = run_tool(
        ToolCall(
            name="check_scholarship",
            arguments={
                "gpa4": 3.65,
                "conduct_score": 92.0,
                "semester_credits": 15,
            },
        ),
        rules,
    )
    assert sch_out == {
        "eligible": True,
        "tier": "Xuất sắc",
        "reasons": [],
        "gpa_classification": "Xuất sắc",
    }


def test_run_tool_returns_error_dict_on_invalid_input() -> None:
    rules = _synthetic_rules()

    # Out-of-range score10 -> {"error": ...} without leaking raw score
    bad_score = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={"courses": [{"name": "Giải tích", "credits": 3, "score10": 12.34}]},
        ),
        rules,
    )
    assert isinstance(bad_score.get("error"), str) and "Giải tích" in bad_score["error"]
    assert "12.34" not in bad_score["error"]

    # Fractional credits rejected
    bad_credits = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={"courses": [{"name": "Giải tích", "credits": 3.5, "score10": 8.0}]},
        ),
        rules,
    )
    assert "error" in bad_credits

    # Missing required field
    missing_courses = run_tool(ToolCall(name="compute_gpa", arguments={}), rules)
    assert "error" in missing_courses

    # Invalid scholarship inputs (no raw input echo)
    bad_sch = run_tool(
        ToolCall(
            name="check_scholarship",
            arguments={"gpa4": 4.99, "conduct_score": 85, "semester_credits": 15},
        ),
        rules,
    )
    assert isinstance(bad_sch.get("error"), str)
    assert "4.99" not in bad_sch["error"]

    # Non-mapping arguments
    bad_args = run_tool(
        ToolCall(name="compute_gpa", arguments="not-a-dict"),  # type: ignore[arg-type]
        rules,
    )
    assert "error" in bad_args

    # Unexpected extra keys rejected per additionalProperties: False without echoing values
    extra_top = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={
                "courses": [{"name": "Giải tích", "credits": 3, "score10": 9.0}],
                "extra_flag": "secret-val-9.99",
            },
        ),
        rules,
    )
    assert "error" in extra_top
    assert "secret-val-9.99" not in extra_top["error"]

    extra_course = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={
                "courses": [{"name": "Giải tích", "credits": 3, "score10": 9.0, "retake": True}]
            },
        ),
        rules,
    )
    assert "error" in extra_course

    extra_sch = run_tool(
        ToolCall(
            name="check_scholarship",
            arguments={
                "gpa4": 3.8,
                "conduct_score": 95,
                "semester_credits": 15,
                "is_final_semester": True,
            },
        ),
        rules,
    )
    assert "error" in extra_sch


def test_run_tool_returns_error_dict_on_unverified_rules() -> None:
    unverified_gpa = _synthetic_rules(verified=False)
    res_gpa = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={"courses": [{"name": "Môn 1", "credits": 3, "score10": 8.5}]},
        ),
        unverified_gpa,
    )
    assert "error" in res_gpa

    unverified_sch = _synthetic_rules(verified=True, scholarship_verified=False)
    res_sch = run_tool(
        ToolCall(
            name="check_scholarship",
            arguments={"gpa4": 3.5, "conduct_score": 85, "semester_credits": 15},
        ),
        unverified_sch,
    )
    assert "error" in res_sch


def test_run_tool_unknown_name() -> None:
    rules = _synthetic_rules()
    res = run_tool(ToolCall(name="drop_database", arguments={}), rules)
    assert res == {"error": "unknown_tool"}


def test_tool_specs_category_enum_and_descriptions() -> None:
    by_name = {spec.name: spec for spec in TOOL_SPECS}
    gpa_params = by_name["compute_gpa"].parameters
    course_props = gpa_params["properties"]["courses"]["items"]["properties"]
    assert gpa_params["properties"]["courses"]["items"]["required"] == [
        "name",
        "credits",
        "score10",
    ]
    assert course_props["category"]["enum"] == [
        "normal",
        "condition",
        "gdtc",
        "gdqp",
        "gdqp_an",
        "pass_only",
        "exempt",
    ]
    cat_desc = course_props["category"]["description"].lower()
    assert "gdqp" in cat_desc and "gdtc" in cat_desc
    attempt_desc = course_props["attempt"]["description"].lower()
    assert "nhân đôi" in attempt_desc or "lần học" in attempt_desc
    assert "thứ tự thời gian" in attempt_desc
    assert "attempt=1" in attempt_desc and "attempt=2" in attempt_desc
    assert "336" not in attempt_desc and "400" not in attempt_desc


def test_infer_excluded_category_positive_negative_and_custom_rules() -> None:
    from ctut_rag.tools.registry import infer_excluded_category
    from ctut_rag.tools.rules import load_rules

    official = load_rules()
    gdqp_names = [
        "Giáo dục Quốc phòng - An ninh",
        "GDQP",
        "GDQP-AN",
        "GDQP1",
        "GDQP2",
        "Giáo dục QP-AN",
        "Giáo dục QP&AN",
        "QPAN",
        "QP-AN",
        "Quốc phòng và An ninh",
        "Giao duc quoc phong an ninh",
        "Gia\u0301o du\u0323c Quô\u0301c pho\u0300ng",
    ]
    for name in gdqp_names:
        assert infer_excluded_category(name, official) == "gdqp", name

    gdtc_names = [
        "Giáo dục thể chất 1",
        "GDTC",
        "GDTC2",
        "GDTC1-Cầu lông",
        "GD Thể chất 1",
        "Giáo dục TC",
        "Thể dục thể thao",
        "giao duc the chat",
    ]
    for name in gdtc_names:
        assert infer_excluded_category(name, official) == "gdtc", name

    negative_names = [
        "Toán rời rạc",
        "An ninh mạng",
        "Luật quốc phòng",
        "Tâm lý học quốc phòng",
        "Sinh lý thể dục thể thao",
        "Quản lý hoạt động thể dục thể thao",
        "Kinh tế thể dục thể thao",
        "Tổ chức thi đấu thể dục thể thao",
        "Lý luận và phương pháp giáo dục thể chất",
        "Lịch sử Giáo dục thể chất",
        "Phương pháp dạy học Giáo dục Quốc phòng",
        "Thể chất",
    ]
    for name in negative_names:
        assert infer_excluded_category(name, official) is None, name

    # Preserves original casing from rules.excluded_categories
    base = _synthetic_rules()
    upper_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories=["GDQP", "GDTC"],
        retake_policy="highest",
    )
    assert infer_excluded_category("GDQP-AN", upper_rules) == "GDQP"
    assert infer_excluded_category("GDTC 1", upper_rules) == "GDTC"

    # Empty or invalid excluded_categories / rules returns None safely
    empty_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories=[],
        retake_policy="highest",
    )
    assert infer_excluded_category("GDQP-AN", empty_rules) is None
    assert infer_excluded_category("GDQP-AN", None) is None  # type: ignore[arg-type]
    str_excl_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories="gdqp",  # type: ignore[arg-type]
        retake_policy="highest",
    )
    assert infer_excluded_category("GDQP-AN", str_excl_rules) is None


def test_run_tool_dev_calc_04_two_layer_guard_and_backward_compat() -> None:
    from ctut_rag.tools.rules import load_rules

    official = load_rules()

    for supplied_cat in (None, "normal"):
        gdqp_course: dict[str, object] = {
            "name": "Giáo dục Quốc phòng - An ninh",
            "credits": 8,
            "score10": 8.5,
        }
        if supplied_cat is not None:
            gdqp_course["category"] = supplied_cat
        out = run_tool(
            ToolCall(
                name="compute_gpa",
                arguments={
                    "courses": [
                        {"name": "Xác suất thống kê", "credits": 3, "score10": 3.5},
                        {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 8.0},
                        {"name": "Tiếng Anh 1", "credits": 3, "score10": 5.2},
                        gdqp_course,
                    ]
                },
            ),
            official,
        )
        assert out["gpa4"] == pytest.approx(1.85)
        assert out["total_credits"] == 10
        assert out["classification"] == "Yếu"
        assert out["inferred_categories"] == {"Giáo dục Quốc phòng - An ninh": "gdqp"}
        gdqp_entry = next(
            b for b in out["breakdown"] if b["name"] == "Giáo dục Quốc phòng - An ninh"
        )
        assert gdqp_entry["category"] == "gdqp"
        assert gdqp_entry["counted"] is False
        assert gdqp_entry["reason"] == "excluded_category"

    # Explicit gdqp omits inferred_categories completely (backward compatible)
    explicit = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={
                "courses": [
                    {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 8.0},
                    {
                        "name": "Giáo dục Quốc phòng - An ninh",
                        "credits": 8,
                        "score10": 8.5,
                        "category": "gdqp",
                    },
                ]
            },
        ),
        official,
    )
    assert "inferred_categories" not in explicit
    assert explicit["total_credits"] == 4

    # Empty/whitespace category still returns error
    for blank in ("", "   "):
        err = run_tool(
            ToolCall(
                name="compute_gpa",
                arguments={
                    "courses": [
                        {
                            "name": "Giáo dục Quốc phòng - An ninh",
                            "credits": 8,
                            "score10": 8.5,
                            "category": blank,
                        }
                    ]
                },
            ),
            official,
        )
        assert "error" in err

    # Multi-attempt consistency: attempt=1 omitted + attempt=2 explicit gdqp
    mixed_attempts = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={
                "courses": [
                    {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 8.0},
                    {"name": "GDQP-AN", "credits": 8, "score10": 7.0, "attempt": 1},
                    {
                        "name": "GDQP-AN",
                        "credits": 8,
                        "score10": 8.5,
                        "category": "gdqp",
                        "attempt": 2,
                    },
                ]
            },
        ),
        official,
    )
    assert "error" not in mixed_attempts
    assert mixed_attempts["total_credits"] == 4
    assert mixed_attempts["inferred_categories"] == {"GDQP-AN": "gdqp"}

    # Identical-score retake on normal course succeeds
    same_score_retake = run_tool(
        ToolCall(
            name="compute_gpa",
            arguments={
                "courses": [
                    {"name": "Xác suất thống kê", "credits": 3, "score10": 3.5, "attempt": 1},
                    {"name": "Xác suất thống kê", "credits": 3, "score10": 3.5, "attempt": 2},
                    {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 8.0},
                ]
            },
        ),
        official,
    )
    assert "error" not in same_score_retake
    assert same_score_retake["total_credits"] == 7


def test_infer_excluded_category_extended_guards_fallbacks_and_immutability() -> None:
    from copy import deepcopy

    from ctut_rag.tools.registry import infer_excluded_category
    from ctut_rag.tools.rules import load_rules

    official = load_rules()
    assert infer_excluded_category("QPAN1", official) == "gdqp"
    assert infer_excluded_category("QPAN2", official) == "gdqp"
    assert infer_excluded_category("Khoa học thể dục thể thao", official) is None
    assert infer_excluded_category("Tâm lý thể dục thể thao", official) is None

    # Candidate-priority fallbacks when "gdqp" is absent
    base = _synthetic_rules()
    gdqp_an_only = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories=["gdqp_an", "condition"],
        retake_policy="highest",
    )
    condition_only = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=base.classification,
        excluded_categories=["CONDITION"],
        retake_policy="highest",
    )
    assert infer_excluded_category("GDQP-AN", gdqp_an_only) == "gdqp_an"
    assert infer_excluded_category("GDQP-AN", condition_only) == "CONDITION"
    assert infer_excluded_category("GDTC 1", condition_only) == "CONDITION"

    # Whitespace/case " NORMAL " triggers Layer-2 inference without mutating caller dicts
    caller_args = {
        "courses": [
            {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 8.0},
            {"name": "QPAN1", "credits": 8, "score10": 8.5, "category": " NORMAL "},
        ]
    }
    snapshot = deepcopy(caller_args)
    out = run_tool(ToolCall(name="compute_gpa", arguments=caller_args), official)
    assert caller_args == snapshot
    assert out["total_credits"] == 4
    assert out["inferred_categories"] == {"QPAN1": "gdqp"}


def test_tool_specs_scholarship_description_is_neutral_and_names_classification_fields() -> None:
    by_name = {spec.name: spec for spec in TOOL_SPECS}
    desc = by_name["check_scholarship"].description
    assert "conduct_classification" in desc
    assert "gpa_classification" in desc
    assert "342" not in desc
    assert "447" not in desc


def test_classify_conduct_score_all_bands_boundaries_and_guards() -> None:
    from ctut_rag.tools.registry import classify_conduct_score
    from ctut_rag.tools.rules import load_rules

    official = load_rules()
    expected_boundaries = [
        (0, "Kém"),
        (34, "Kém"),
        (35, "Yếu"),
        (49, "Yếu"),
        (50, "Trung bình"),
        (64, "Trung bình"),
        (65, "Khá"),
        (79, "Khá"),
        (80, "Tốt"),
        (89, "Tốt"),
        (90, "Xuất sắc"),
        (100, "Xuất sắc"),
    ]
    for score, label in expected_boundaries:
        assert classify_conduct_score(score, official) == label, score

    # Invalid conduct_score types/bounds -> None
    for bad_score in (-1, 101, True, False, 85.0, "85"):
        assert classify_conduct_score(bad_score, official) is None  # type: ignore[arg-type]

    # Invalid rules / missing scholarship / missing conduct_classification -> None
    base = _synthetic_rules()
    assert classify_conduct_score(85, None) is None  # type: ignore[arg-type]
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
    assert classify_conduct_score(85, no_sch) is None
    assert classify_conduct_score(85, base) is None  # conduct_classification=None

    def _rules_with_sch(
        *,
        verified: bool = True,
        source_doc_id: str = "hb-doc",
        conduct_source_doc_id: str | None = "drl-doc",
        article: str = "Điều 2, Điều 3",
        cohort_applicable: str = "K2025",
        conduct_cls: object = None,
    ) -> GradingRules:
        return GradingRules(
            source_doc_id=base.source_doc_id,
            article=base.article,
            cohort_applicable=base.cohort_applicable,
            verified=True,
            bands=base.bands,
            classification=base.classification,
            excluded_categories=base.excluded_categories,
            retake_policy="highest",
            scholarship=ScholarshipRules(
                source_doc_id=source_doc_id,
                conduct_source_doc_id=conduct_source_doc_id,
                article=article,
                cohort_applicable=cohort_applicable,
                verified=verified,
                min_semester_credits=12,
                tiers=[ScholarshipTier(label="Khá", min_gpa=2.5, min_conduct=65)],
                conduct_classification=conduct_cls,  # type: ignore[arg-type]
            ),
        )

    valid_table = [(90, "Xuất sắc"), (80, "Tốt"), (65, "Khá"), (0, "Kém")]
    assert (
        classify_conduct_score(85, _rules_with_sch(verified=False, conduct_cls=valid_table)) is None
    )

    # All 4 provenance fields must be non-empty and non-sentinel
    for bad_val in ("", "   ", "chưa có trong tài liệu"):
        assert classify_conduct_score(
            85, _rules_with_sch(source_doc_id=bad_val, conduct_cls=valid_table)
        ) is None
        assert classify_conduct_score(
            85, _rules_with_sch(conduct_source_doc_id=bad_val, conduct_cls=valid_table)
        ) is None
        assert classify_conduct_score(
            85, _rules_with_sch(article=bad_val, conduct_cls=valid_table)
        ) is None
        assert classify_conduct_score(
            85, _rules_with_sch(cohort_applicable=bad_val, conduct_cls=valid_table)
        ) is None
    assert classify_conduct_score(
        85, _rules_with_sch(conduct_source_doc_id=None, conduct_cls=valid_table)
    ) is None

    # Unsorted valid partial table sorts descending and returns None below floor
    unsorted_rules = _rules_with_sch(
        conduct_cls=[(65, "Khá"), (90, "Xuất sắc"), (80, "Tốt")]
    )
    assert classify_conduct_score(90, unsorted_rules) == "Xuất sắc"
    assert classify_conduct_score(85, unsorted_rules) == "Tốt"
    assert classify_conduct_score(60, unsorted_rules) is None

    # All-or-nothing: a single malformed row invalidates the entire lookup
    malformed_tables: list[object] = [
        [(90, "Xuất sắc"), (80.5, "Tốt"), (65, "Khá"), (0, "Kém")],
        [(90, "Xuất sắc"), (90, "Tốt"), (0, "Kém")],
        [(90, "Khá"), (0, "khá")],
        ["90"],
    ]
    for table in malformed_tables:
        assert classify_conduct_score(85, _rules_with_sch(conduct_cls=table)) is None


def test_classify_gpa_score_all_bands_rounding_and_guards() -> None:
    from ctut_rag.tools.registry import classify_gpa_score
    from ctut_rag.tools.rules import load_rules

    official = load_rules()
    expected = [
        (4.0, "Xuất sắc"),
        (3.60, "Xuất sắc"),
        (3.59, "Giỏi"),
        (3.20, "Giỏi"),
        (3.19, "Khá"),
        (2.50, "Khá"),
        (2.49, "Trung bình"),
        (2.00, "Trung bình"),
        (1.99, "Yếu"),
        (1.00, "Yếu"),
        (0.99, "Kém"),
        (0.0, "Kém"),
        (-0.0, "Kém"),
        (3.595, "Xuất sắc"),
        (3.594, "Giỏi"),
    ]
    for gpa_val, label in expected:
        assert classify_gpa_score(gpa_val, official) == label, gpa_val

    for bad_gpa in (-0.01, 4.01, float("nan"), float("inf"), float("-inf"), True, "3.5"):
        assert classify_gpa_score(bad_gpa, official) is None  # type: ignore[arg-type]

    base = _synthetic_rules()
    assert classify_gpa_score(3.5, None) is None  # type: ignore[arg-type]
    assert classify_gpa_score(3.5, _synthetic_rules(verified=False)) is None

    for bad_val in ("", "   ", "chưa có trong tài liệu"):
        assert classify_gpa_score(
            3.5,
            GradingRules(
                source_doc_id=bad_val,
                article=base.article,
                cohort_applicable=base.cohort_applicable,
                verified=True,
                bands=base.bands,
                classification=base.classification,
                excluded_categories=base.excluded_categories,
                retake_policy="highest",
            ),
        ) is None
        assert classify_gpa_score(
            3.5,
            GradingRules(
                source_doc_id=base.source_doc_id,
                article=bad_val,
                cohort_applicable=base.cohort_applicable,
                verified=True,
                bands=base.bands,
                classification=base.classification,
                excluded_categories=base.excluded_categories,
                retake_policy="highest",
            ),
        ) is None
        assert classify_gpa_score(
            3.5,
            GradingRules(
                source_doc_id=base.source_doc_id,
                article=base.article,
                cohort_applicable=bad_val,
                verified=True,
                bands=base.bands,
                classification=base.classification,
                excluded_categories=base.excluded_categories,
                retake_policy="highest",
            ),
        ) is None

    # All-or-nothing malformed classification row -> None
    bad_cls_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=[(3.6, "Xuất sắc"), (3.2, ""), (0.0, "Kém")],
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
    )
    assert classify_gpa_score(3.8, bad_cls_rules) is None

    # Unsorted valid partial table returns None below floor and normalizes NFD labels to NFC
    unsorted_nfd_rules = GradingRules(
        source_doc_id=base.source_doc_id,
        article=base.article,
        cohort_applicable=base.cohort_applicable,
        verified=True,
        bands=base.bands,
        classification=[
            (2.5, "Kha\u0301"),
            (3.6, "Xuâ\u0301t să\u0301c"),
            (3.2, "Gio\u0309i"),
        ],
        excluded_categories=base.excluded_categories,
        retake_policy="highest",
    )
    assert classify_gpa_score(3.60, unsorted_nfd_rules) == "Xuất sắc"
    assert classify_gpa_score(3.35, unsorted_nfd_rules) == "Giỏi"
    assert classify_gpa_score(2.50, unsorted_nfd_rules) == "Khá"
    assert classify_gpa_score(2.49, unsorted_nfd_rules) is None


def test_run_tool_check_scholarship_attaches_deterministic_classifications() -> None:
    from ctut_rag.tools.rules import load_rules

    official = load_rules()

    cases = [
        # (arguments, expected_eligible, expected_tier, expected_gpa_cls, expected_conduct_cls)
        ({"gpa4": 3.35, "conduct_score": 85, "semester_credits": 15}, True, "Giỏi", "Giỏi", "Tốt"),
        (
            {
                "gpa4": 3.40,
                "conduct_score": 90,
                "semester_credits": 16,
                "min_course_score10": 4.2,
            },
            False,
            None,
            "Giỏi",
            "Xuất sắc",
        ),
        (
            {"gpa4": 3.70, "conduct_score": 92, "semester_credits": 10},
            False,
            None,
            "Xuất sắc",
            "Xuất sắc",
        ),
        (
            {"gpa4": 3.68, "conduct_score": 76, "semester_credits": 14},
            True,
            "Khá",
            "Xuất sắc",
            "Khá",
        ),
        (
            {"gpa4": 3.65, "conduct_score": 88, "semester_credits": 16},
            True,
            "Giỏi",
            "Xuất sắc",
            "Tốt",
        ),
        (
            {"gpa4": 2.10, "conduct_score": 58, "semester_credits": 9},
            False,
            None,
            "Trung bình",
            "Trung bình",
        ),
        # Whole-number JSON float conduct_score coerces to int inside run_tool
        (
            {"gpa4": 3.35, "conduct_score": 85.0, "semester_credits": 15},
            True,
            "Giỏi",
            "Giỏi",
            "Tốt",
        ),
    ]
    for args, exp_elig, exp_tier, exp_gpa_cls, exp_conduct_cls in cases:
        out = run_tool(ToolCall(name="check_scholarship", arguments=args), official)
        assert "error" not in out
        assert out["eligible"] is exp_elig
        assert out["tier"] == exp_tier
        assert out["gpa_classification"] == exp_gpa_cls
        assert out["conduct_classification"] == exp_conduct_cls

    # rules.verified=False + scholarship.verified=True -> conduct_classification only
    sch_only_rules = GradingRules(
        source_doc_id=official.source_doc_id,
        article=official.article,
        cohort_applicable=official.cohort_applicable,
        verified=False,
        bands=official.bands,
        classification=official.classification,
        excluded_categories=official.excluded_categories,
        retake_policy=official.retake_policy,
        scholarship=official.scholarship,
    )
    sch_only_out = run_tool(
        ToolCall(
            name="check_scholarship",
            arguments={"gpa4": 3.35, "conduct_score": 85, "semester_credits": 15},
        ),
        sch_only_rules,
    )
    assert sch_only_out["eligible"] is True
    assert sch_only_out["tier"] == "Giỏi"
    assert sch_only_out["conduct_classification"] == "Tốt"
    assert "gpa_classification" not in sch_only_out

    # Error path omits both classification keys and does not echo raw scores
    for bad_args, leaked_token in (
        ({"gpa4": 4.99, "conduct_score": 85, "semester_credits": 15}, "4.99"),
        ({"gpa4": 3.35, "conduct_score": 105, "semester_credits": 15}, "105"),
    ):
        err = run_tool(ToolCall(name="check_scholarship", arguments=bad_args), official)
        assert "error" in err
        assert "gpa_classification" not in err
        assert "conduct_classification" not in err
        assert leaked_token not in err["error"]
