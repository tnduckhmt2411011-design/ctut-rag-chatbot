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
