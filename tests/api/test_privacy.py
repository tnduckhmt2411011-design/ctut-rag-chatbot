import json
import logging
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import RateLimiter, create_app
from ctut_rag.api.safe_logging import log_event, redact_for_log
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMResponse, Message, ToolCall, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk
from ctut_rag.tools.rules import Band, GradingRules


def _sample_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id="qc-336:0",
            doc_id="qc-336",
            text="Điều 9: Thang điểm quy đổi 4 bậc theo QĐ 336/2025.",
            title="Quy chế đào tạo trình độ đại học 2025",
            article="Điều 9",
            page=10,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url="https://ctuet.edu.vn/qc-336.pdf",
            cohort_from=2025,
            cohort_to=None,
        ),
        score=0.92,
    )


def _synthetic_rules() -> GradingRules:
    return GradingRules(
        source_doc_id="synthetic-doc",
        article="Điều 9",
        cohort_applicable="Fixture khóa test",
        verified=True,
        bands=[
            Band(min_score=9.5, letter="A+", point4=4.0),
            Band(min_score=8.5, letter="A", point4=3.8),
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
    )


class _StubRetriever:
    def __init__(self, items: list[RetrievedChunk]) -> None:
        self._items = items

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, cohort
        return list(self._items[:k])


class _ToolOrEchoLLM:
    def __init__(self, *, trigger_gpa_tool: bool = False) -> None:
        self._trigger_gpa_tool = trigger_gpa_tool
        self.calls: list[list[Message]] = []

    @property
    def model_id(self) -> str:
        return "fake/privacy-llm"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del tools
        self.calls.append(list(messages))
        if self._trigger_gpa_tool and len(self.calls) == 1:
            return LLMResponse(
                text="",
                tool_calls=[
                    ToolCall(
                        name="compute_gpa",
                        arguments={
                            "courses": [
                                {"name": "Giải tích 1", "credits": 3, "score10": 8.5},
                            ]
                        },
                    )
                ],
                latency_s=0.01,
                input_tokens=15,
                output_tokens=10,
                model=self.model_id,
            )
        return LLMResponse(
            text="Theo quy chế CTUT [1].",
            tool_calls=[],
            latency_s=0.01,
            input_tokens=15,
            output_tokens=8,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        yield "Theo quy chế [1]."


def test_redact_removes_student_id_email_phone() -> None:
    sample = (
        "Sinh viên MSSV 2311005 (hoặc mã SV CT210099, ID 21001234), "
        "email an.nv@student.ctuet.edu.vn, SĐT +84 912 345 678 / 0939123456, "
        "nhập môn Giải tích điểm: 8.5 (3 tín chỉ), GPA 3.45, ĐRL 88 theo QĐ 336/2025."
    )
    redacted = redact_for_log(sample)

    assert "2311005" not in redacted
    assert "CT210099" not in redacted
    assert "21001234" not in redacted
    assert "an.nv@student.ctuet.edu.vn" not in redacted
    assert "912 345 678" not in redacted
    assert "0939123456" not in redacted
    assert "8.5" not in redacted
    assert "3 tín chỉ" not in redacted
    assert "3.45" not in redacted
    assert "88" not in redacted
    # Official document reference must remain intact
    assert "QĐ 336/2025" in redacted


def test_tool_arguments_never_logged(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rules = _synthetic_rules()
    log_file = tmp_path / "events.jsonl"
    cfg = Settings(_env_file=None, gemini_api_key=None, log_consent=True)
    llm = _ToolOrEchoLLM(trigger_gpa_tool=True)
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm,
        min_score=0.05,
        rules=rules,
    )
    app = create_app(pipeline=pipeline, settings=cfg, rules=rules, log_path=log_file)

    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as client:
            chat_resp = client.post(
                "/chat",
                json={
                    "question": "Tính GPA cho môn Giải tích 1 đạt 8.5 điểm với 3 tín chỉ.",
                    "consent": True,
                },
            )
            tools_resp = client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Giải tích 1", "credits": 3, "score10": 8.5}]},
            )

    captured = capsys.readouterr()
    assert chat_resp.status_code == 200
    assert tools_resp.status_code == 200
    assert len(llm.calls) == 2

    all_logs = "\n".join(
        [
            caplog.text,
            captured.out,
            captured.err,
            log_file.read_text(encoding="utf-8") if log_file.exists() else "",
        ]
    )
    assert "8.5" not in all_logs
    assert "tool_arguments" not in all_logs

    # Direct call rejecting forbidden `tool_arguments` key anywhere in event payload
    with pytest.raises(ValueError, match="tool_arguments"):
        log_event(
            {"endpoint": "/chat", "tool_arguments": {"score10": 8.5}},
            settings=cfg,
            consent=True,
            log_path=log_file,
        )
    with pytest.raises(ValueError, match="tool_arguments"):
        log_event(
            {"endpoint": "/chat", "nested": [{"tool_arguments": {"gpa4": 3.5}}]},
            settings=cfg,
            consent=True,
            log_path=log_file,
        )


def test_422_validation_error_never_logs_raw_input(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rules = _synthetic_rules()
    log_file = tmp_path / "events.jsonl"
    cfg = Settings(_env_file=None, gemini_api_key=None, log_consent=True)
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=_ToolOrEchoLLM(),
        min_score=0.05,
        rules=rules,
    )
    app = create_app(pipeline=pipeline, settings=cfg, rules=rules, log_path=log_file)

    with caplog.at_level(logging.DEBUG):
        with TestClient(app) as client:
            r_domain = client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Giải tích", "credits": 3, "score10": 12.34}]},
            )
            r_pydantic = client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Giải tích", "credits": 3, "score10": "12.34-raw"}]},
            )

    captured = capsys.readouterr()
    assert r_domain.status_code == 422
    assert r_pydantic.status_code == 422
    assert "12.34" not in r_domain.text
    assert "12.34" not in r_pydantic.text
    for err in r_pydantic.json()["detail"]:
        assert "input" not in err
        assert "ctx" not in err

    combined = "\n".join([caplog.text, captured.out, captured.err])
    assert "12.34" not in combined
    assert not log_file.exists()


def test_no_log_written_without_consent(tmp_path: Path) -> None:
    rules = _synthetic_rules()
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=_ToolOrEchoLLM(),
        min_score=0.05,
        rules=rules,
    )

    # 1. Server log_consent=False + request consent=False -> no log
    # 2. Server log_consent=False + request consent=True -> no log
    # 3. Server log_consent=True  + request consent=False -> no log
    for server_consent, req_consent in ((False, False), (False, True), (True, False)):
        log_file = tmp_path / f"s_{server_consent}_r_{req_consent}.jsonl"
        cfg = Settings(_env_file=None, gemini_api_key=None, log_consent=server_consent)
        app = create_app(pipeline=pipeline, settings=cfg, rules=rules, log_path=log_file)
        with TestClient(app) as client:
            resp = client.post(
                "/chat",
                json={"question": "Quy chế học bổng?", "consent": req_consent},
            )
            assert resp.status_code == 200
        assert not log_file.exists()
        assert (
            log_event(
                {"endpoint": "/chat", "question": "Hỏi quy chế?"},
                settings=cfg,
                consent=req_consent,
                log_path=log_file,
            )
            is False
        )
        assert not log_file.exists()

    # 4. Both True -> writes exactly 1 redacted JSONL line
    ok_log = tmp_path / "consented.jsonl"
    cfg_ok = Settings(_env_file=None, gemini_api_key=None, log_consent=True)
    app_ok = create_app(pipeline=pipeline, settings=cfg_ok, rules=rules, log_path=ok_log)
    with TestClient(app_ok) as client:
        resp = client.post(
            "/chat",
            json={
                "question": "Quy định cho sinh viên email test@ctuet.edu.vn SĐT 0912345678?",
                "consent": True,
            },
        )
        assert resp.status_code == 200
    assert ok_log.is_file()
    entries = [json.loads(line) for line in ok_log.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert "test@ctuet.edu.vn" not in entries[0]["question"]
    assert "0912345678" not in entries[0]["question"]
    assert "tool_arguments" not in entries[0]


def test_rate_limit_returns_429_after_20_requests() -> None:
    rules = _synthetic_rules()
    now = 1000.0
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=_ToolOrEchoLLM(),
        min_score=0.05,
        rules=rules,
    )

    # trust_proxy=False: X-Forwarded-For spoofing MUST be ignored
    cfg_no_proxy = Settings(_env_file=None, gemini_api_key=None, trust_proxy=False)
    limiter = RateLimiter(max_requests=20, window_seconds=60.0, clock=lambda: now)
    app_no_proxy = create_app(
        pipeline=pipeline,
        settings=cfg_no_proxy,
        rules=rules,
        rate_limiter=limiter,
    )
    with TestClient(app_no_proxy) as client:
        for i in range(20):
            r = client.post(
                "/chat",
                json={"question": "Quy định đào tạo CTUT?"},
                headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
            )
            assert r.status_code == 200
        # 21st request even with a new spoofed header returns 429
        r21 = client.post(
            "/chat",
            json={"question": "Quy định đào tạo CTUT?"},
            headers={"X-Forwarded-For": "10.0.0.99"},
        )
        assert r21.status_code == 429
        assert "quá nhiều yêu cầu" in r21.json()["detail"].lower()
        # Health check remains accessible while rate limited
        assert client.get("/health").status_code == 200

        # Advancing clock past 60s window resets quota cleanly
        now = 1061.0
        r_after = client.post("/chat", json={"question": "Quy định đào tạo CTUT?"})
        assert r_after.status_code == 200

    # trust_proxy=True: distinct client IPs in X-Forwarded-For track separate quotas
    cfg_proxy = Settings(_env_file=None, gemini_api_key=None, trust_proxy=True)
    limiter_proxy = RateLimiter(max_requests=20, window_seconds=60.0, clock=lambda: now)
    app_proxy = create_app(
        pipeline=pipeline,
        settings=cfg_proxy,
        rules=rules,
        rate_limiter=limiter_proxy,
    )
    with TestClient(app_proxy) as client:
        for _ in range(20):
            assert (
                client.post(
                    "/chat",
                    json={"question": "Quy định đào tạo CTUT?"},
                    headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.1"},
                ).status_code
                == 200
            )
        assert (
            client.post(
                "/chat",
                json={"question": "Quy định đào tạo CTUT?"},
                headers={"X-Forwarded-For": "203.0.113.10"},
            ).status_code
            == 429
        )
        # Separate downstream client behind the proxy stays allowed
        assert (
            client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Toán", "credits": 3, "score10": 8.0}]},
                headers={"X-Forwarded-For": "203.0.113.20"},
            ).status_code
            == 200
        )


def test_question_over_1000_chars_rejected() -> None:
    rules = _synthetic_rules()
    llm = _ToolOrEchoLLM()
    pipeline = RagPipeline(
        retriever=_StubRetriever([_sample_chunk()]),
        llm=llm,
        min_score=0.05,
        rules=rules,
    )
    app = create_app(pipeline=pipeline, rules=rules)

    with TestClient(app) as client:
        ok_resp = client.post("/chat", json={"question": "a" * 1000})
        assert ok_resp.status_code == 200

        too_long = "Quy định " + ("z" * 1000)
        bad_resp = client.post("/chat", json={"question": too_long})
        assert bad_resp.status_code == 422
        assert "1000" in bad_resp.text
        assert "zzzzzzzzzz" not in bad_resp.text
        for err in bad_resp.json()["detail"]:
            assert "input" not in err
            assert "ctx" not in err
