import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import create_app
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk
from ctut_rag.tools.gpa import Course, compute_gpa
from ctut_rag.tools.rules import (
    Band,
    GradingRules,
    ScholarshipRules,
    ScholarshipTier,
)
from ctut_rag.tools.scholarship import check_scholarship


def _synthetic_rules(*, verified: bool = True, scholarship_verified: bool = True) -> GradingRules:
    return GradingRules(
        source_doc_id="synthetic-doc",
        article="Điều 8, Điều 9",
        cohort_applicable="Fixture khóa test",
        verified=verified,
        bands=[
            Band(min_score=9.5, letter="A+", point4=4.0),
            Band(min_score=8.5, letter="A", point4=3.8),
            Band(min_score=8.0, letter="B+", point4=3.5),
            Band(min_score=7.0, letter="B", point4=3.0),
            Band(min_score=6.5, letter="C+", point4=2.5),
            Band(min_score=5.5, letter="C", point4=2.0),
            Band(min_score=5.0, letter="D+", point4=1.5),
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
        scholarship=ScholarshipRules(
            source_doc_id="synthetic-hb",
            conduct_source_doc_id="synthetic-drl",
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


class _ExplodingLLM:
    def __init__(self) -> None:
        self.called = False

    @property
    def model_id(self) -> str:
        return "exploding/llm"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del messages, tools
        self.called = True
        raise AssertionError("Endpoint /tools/* không bao giờ được phép gọi LLM.")

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        self.called = True
        raise AssertionError("Endpoint /tools/* không bao giờ được phép gọi LLM.")


class _EmptyRetriever:
    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, k, cohort
        return []


def test_tools_gpa_endpoint_never_calls_llm() -> None:
    rules = _synthetic_rules()
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=rules)
    app = create_app(pipeline=pipeline, rules=rules)

    with TestClient(app) as client:
        resp = client.post(
            "/tools/gpa",
            json={
                "courses": [
                    {"name": "Giải tích 1", "credits": 3, "score10": 8.6},
                    {"name": "Nhập môn lập trình", "credits": 4, "score10": 7.5},
                    {"name": "Triết học", "credits": 3, "score10": 6.8},
                ]
            },
        )

    assert resp.status_code == 200
    assert llm.called is False
    body = resp.json()
    assert set(body.keys()) == {"gpa4", "total_credits", "classification", "breakdown"}
    assert body["gpa4"] == pytest.approx(3.09)
    assert body["total_credits"] == 10
    assert body["classification"] == "Khá"
    assert len(body["breakdown"]) == 3


def test_tools_gpa_invalid_input_returns_422_vietnamese_message() -> None:
    rules = _synthetic_rules()
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=rules)
    app = create_app(pipeline=pipeline, rules=rules)

    with TestClient(app) as client:
        resp = client.post(
            "/tools/gpa",
            json={"courses": [{"name": "Giải tích 1", "credits": 3, "score10": 12.34}]},
        )

    assert resp.status_code == 422
    assert llm.called is False
    body = resp.json()
    assert isinstance(body["detail"], str)
    assert "Giải tích 1" in body["detail"]
    assert "Điểm" in body["detail"]
    assert "12.34" not in resp.text


def test_tools_validation_error_422_does_not_log_raw_input(
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rules = _synthetic_rules()
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=rules)
    app = create_app(pipeline=pipeline, rules=rules)

    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as client:
            # 1) Domain InvalidInputError with raw numeric score
            r1 = client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Vật lý", "credits": 3, "score10": 12.34}]},
            )
            # 2) Pydantic RequestValidationError with raw non-numeric input
            r2 = client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Vật lý", "credits": 3, "score10": "12.34-secret"}]},
            )
            # 3) Scholarship endpoint Pydantic validation error
            r3 = client.post(
                "/tools/scholarship",
                json={
                    "courses": [{"name": "Toán", "credits": 3, "score10": 8.5}],
                    "conduct_score": "99-secret-conduct",
                    "semester_credits": 15,
                },
            )

    captured = capsys.readouterr()
    combined_logs = "\n".join([caplog.text, captured.out, captured.err])

    assert r1.status_code == 422
    assert r2.status_code == 422
    assert r3.status_code == 422
    for resp in (r1, r2, r3):
        assert "12.34" not in resp.text
        assert "99-secret-conduct" not in resp.text
    for err in r2.json()["detail"]:
        assert "input" not in err
        assert "ctx" not in err
    assert "12.34" not in combined_logs
    assert "99-secret-conduct" not in combined_logs


def test_tools_scholarship_endpoint_matches_function_result() -> None:
    rules = _synthetic_rules()
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=rules)
    app = create_app(pipeline=pipeline, rules=rules)

    courses_payload = [
        {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 9.5},
        {"name": "Mạng máy tính", "credits": 4, "score10": 8.8},
        {"name": "Hệ điều hành", "credits": 4, "score10": 8.2},
        {"name": "Giáo dục thể chất", "credits": 1, "score10": 7.0, "category": "gdtc"},
    ]
    courses_objs = [Course(**item) for item in courses_payload]
    expected_gpa = compute_gpa(courses_objs, rules)
    expected_sch = check_scholarship(expected_gpa.gpa4, 86, 12, rules)

    with TestClient(app) as client:
        resp = client.post(
            "/tools/scholarship",
            json={
                "courses": courses_payload,
                "conduct_score": 86,
                "semester_credits": 12,
            },
        )
        # Course with score < 5.0 triggers QĐ 447 Điều 2 khoản 1 ineligibility (single reason)
        resp_low_course = client.post(
            "/tools/scholarship",
            json={
                "courses": [
                    {"name": "Môn 1", "credits": 4, "score10": 9.6},
                    {"name": "Môn 2", "credits": 4, "score10": 9.6},
                    {"name": "Môn 3", "credits": 4, "score10": 4.2},
                ],
                "conduct_score": 92,
                "semester_credits": 12,
            },
        )

    assert resp.status_code == 200
    assert llm.called is False
    assert resp.json() == {
        "eligible": expected_sch.eligible,
        "tier": expected_sch.tier,
        "reasons": expected_sch.reasons,
    }
    assert resp_low_course.status_code == 200
    assert resp_low_course.json()["eligible"] is False
    assert resp_low_course.json()["tier"] is None
    assert len(resp_low_course.json()["reasons"]) == 1
    assert "5.0" in resp_low_course.json()["reasons"][0]
    assert "4.2" not in resp_low_course.json()["reasons"][0]


def test_tools_scholarship_uses_first_attempt_only_and_requires_attempt_1() -> None:
    rules = _synthetic_rules()
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=rules)
    app = create_app(pipeline=pipeline, rules=rules)

    with TestClient(app) as client:
        # Attempt 1 is 5.0 (D+ -> 1.5), attempt 2 retake is 9.5 (A+ -> 4.0);
        # second course attempt 1 is 9.5 (A+ -> 4.0).
        # Cumulative highest would be 4.00 (Xuất sắc), but QĐ 447 Điều 2 khoản 1 uses
        # first-attempt scores only: (3*1.5 + 3*4.0) / 6 = 2.75 (Khá).
        resp_retake = client.post(
            "/tools/scholarship",
            json={
                "courses": [
                    {"name": "Toán cao cấp", "credits": 3, "score10": 5.0, "attempt": 1},
                    {"name": "Toán cao cấp", "credits": 3, "score10": 9.5, "attempt": 2},
                    {"name": "Vật lý", "credits": 3, "score10": 9.5, "attempt": 1},
                ],
                "conduct_score": 95,
                "semester_credits": 15,
            },
        )
        # Missing attempt=1 for a non-excluded course -> 422 without leaking scores
        resp_missing_a1 = client.post(
            "/tools/scholarship",
            json={
                "courses": [
                    {"name": "Toán cao cấp", "credits": 3, "score10": 9.5, "attempt": 2},
                    {"name": "Vật lý", "credits": 3, "score10": 9.5, "attempt": 1},
                ],
                "conduct_score": 95,
                "semester_credits": 15,
            },
        )

    assert resp_retake.status_code == 200
    assert resp_retake.json() == {"eligible": True, "tier": "Khá", "reasons": []}
    assert resp_missing_a1.status_code == 422
    assert "Toán cao cấp" in resp_missing_a1.json()["detail"]
    assert "9.5" not in resp_missing_a1.text
    assert llm.called is False


def test_injected_pipeline_create_app_never_loads_rules_from_disk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbid_disk_rules() -> GradingRules:
        raise AssertionError("create_app(pipeline=...) không được đọc rules từ đĩa.")

    monkeypatch.setattr("ctut_rag.api.main.load_rules", _forbid_disk_rules)
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    assert app.state.pipeline is pipeline
    assert getattr(app.state, "rules", None) is None

    # When pipeline carries rules, app.state.rules is eagerly wired even before lifespan entry
    rules = _synthetic_rules()
    p_with_rules = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=rules)
    app_eager = create_app(pipeline=p_with_rules)
    assert app_eager.state.rules is rules


def test_tools_unverified_rules_return_501() -> None:
    unverified_all = _synthetic_rules(verified=False, scholarship_verified=False)
    llm = _ExplodingLLM()
    pipeline = RagPipeline(
        retriever=_EmptyRetriever(),
        llm=llm,
        min_score=0.05,
        rules=unverified_all,
    )
    app = create_app(pipeline=pipeline, rules=unverified_all)

    with TestClient(app) as client:
        r_gpa = client.post(
            "/tools/gpa",
            json={"courses": [{"name": "Môn 1", "credits": 3, "score10": 8.0}]},
        )
        r_sch = client.post(
            "/tools/scholarship",
            json={
                "courses": [{"name": "Môn 1", "credits": 3, "score10": 8.0}],
                "conduct_score": 85,
                "semester_credits": 15,
            },
        )

    assert r_gpa.status_code == 501
    assert r_gpa.json() == {"detail": "Chưa có quy định trong tài liệu đã đối chiếu"}
    assert r_sch.status_code == 501
    assert r_sch.json() == {"detail": "Chưa có quy định trong tài liệu đã đối chiếu"}
    assert llm.called is False


def test_lifespan_fails_fast_when_rules_invalid_without_disk_side_effects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _broken_rules() -> GradingRules:
        raise ValueError("grading rules broken")

    monkeypatch.setattr("ctut_rag.api.main.load_rules", _broken_rules)
    qdrant_dir = tmp_path / "qdrant"
    cfg = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        llm_backend="ollama",
        gemini_api_key=None,
    )
    with pytest.raises(ValueError, match="grading rules broken"):
        with TestClient(create_app(settings=cfg)):
            pass
    assert not qdrant_dir.exists()
    assert not (tmp_path / "embed_cache").exists()


def test_tools_scholarship_official_rules_keeps_response_schema_unchanged() -> None:
    from ctut_rag.tools.rules import load_rules

    official = load_rules()
    llm = _ExplodingLLM()
    pipeline = RagPipeline(retriever=_EmptyRetriever(), llm=llm, min_score=0.05, rules=official)
    app = create_app(pipeline=pipeline, rules=official)

    with TestClient(app) as client:
        resp = client.post(
            "/tools/scholarship",
            json={
                "courses": [
                    {"name": "Cơ sở dữ liệu", "credits": 4, "score10": 8.6},
                    {"name": "Mạng máy tính", "credits": 4, "score10": 7.5},
                    {"name": "Hệ điều hành", "credits": 4, "score10": 8.2},
                ],
                "conduct_score": 85,
                "semester_credits": 15,
            },
        )

    assert resp.status_code == 200
    assert llm.called is False
    assert set(resp.json().keys()) == {"eligible", "tier", "reasons"}
