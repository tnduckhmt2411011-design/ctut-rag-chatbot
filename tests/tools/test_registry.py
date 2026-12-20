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
    assert sch_out == {"eligible": True, "tier": "Xuất sắc", "reasons": []}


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
