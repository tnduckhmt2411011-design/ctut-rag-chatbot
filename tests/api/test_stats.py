from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import RateLimiter, create_app
from ctut_rag.api.stats import StatsCollector
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMError, LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk


def _sample_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id="qc:0",
            doc_id="qc",
            text="Điều 9: Sinh viên đạt GPA từ 3.60 trở lên xếp loại Xuất sắc.",
            title="Quy chế đào tạo",
            article="Điều 9",
            page=10,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url="https://ctuet.edu.vn/qc.pdf",
        ),
        score=0.92,
    )


class _FakeRetriever:
    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, k, cohort
        return [_sample_chunk()]


class _ControllableLLM:
    def __init__(self) -> None:
        self.fail_next = False
        self.fail_mid_stream = False

    @property
    def model_id(self) -> str:
        return "fake/stats-llm"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del messages, tools
        if self.fail_next:
            self.fail_next = False
            raise LLMError("Upstream busy", status_code=503)
        return LLMResponse(
            text="Theo quy chế [1], Xuất sắc từ 3.60.",
            tool_calls=[],
            latency_s=0.02,
            input_tokens=20,
            output_tokens=10,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        if self.fail_next:
            self.fail_next = False
            raise LLMError("Upstream busy pre-stream", status_code=503)

        def _gen() -> Iterator[str]:
            if self.fail_mid_stream:
                self.fail_mid_stream = False
                yield "Phần đầu "
                raise LLMError("Mid-stream failure", status_code=503)
            yield "Theo quy chế [1]."

        return _gen()


def test_stats_requires_admin_token() -> None:
    pipeline = RagPipeline(retriever=_FakeRetriever(), llm=_ControllableLLM(), min_score=0.05)

    # 1. Fail-closed when ADMIN_TOKEN is unset (None) even if header is supplied.
    cfg_unset = Settings(_env_file=None, gemini_api_key=None, admin_token=None)
    app_unset = create_app(pipeline=pipeline, settings=cfg_unset)
    with TestClient(app_unset) as client:
        r_no_hdr = client.get("/stats")
        assert r_no_hdr.status_code == 401
        assert r_no_hdr.headers.get("cache-control") == "no-store"
        r_hdr_unset = client.get("/stats", headers={"X-Admin-Token": "anything"})
        assert r_hdr_unset.status_code == 401
        assert r_hdr_unset.headers.get("cache-control") == "no-store"

    # 2. Enforce exact token match when ADMIN_TOKEN is configured (including non-ASCII config).
    cfg_non_ascii = Settings(_env_file=None, gemini_api_key=None, admin_token="mật-khẩu")
    app_non_ascii = create_app(pipeline=pipeline, settings=cfg_non_ascii)
    with TestClient(app_non_ascii) as client:
        r_non_ascii = client.get("/stats", headers={"X-Admin-Token": "wrong"})
        assert r_non_ascii.status_code == 401
        assert r_non_ascii.headers.get("cache-control") == "no-store"

    cfg = Settings(_env_file=None, gemini_api_key=None, admin_token="secret-admin-42")
    app = create_app(pipeline=pipeline, settings=cfg)
    with TestClient(app) as client:
        r_missing = client.get("/stats")
        assert r_missing.status_code == 401
        assert r_missing.headers.get("cache-control") == "no-store"
        r_wrong = client.get("/stats", headers={"X-Admin-Token": "wrong"})
        assert r_wrong.status_code == 401
        assert r_wrong.headers.get("cache-control") == "no-store"

        ok_resp = client.get("/stats", headers={"X-Admin-Token": "secret-admin-42"})
        assert ok_resp.status_code == 200
        assert ok_resp.headers.get("cache-control") == "no-store"
        assert ok_resp.json() == {
            "requests_total": 0,
            "refusals_total": 0,
            "llm_errors_total": 0,
            "latency_p50_s": None,
            "latency_p95_s": None,
            "feedback_up": 0,
            "feedback_down": 0,
        }


def test_stats_contains_no_question_text(tmp_path: Path) -> None:
    llm = _ControllableLLM()
    pipeline = RagPipeline(retriever=_FakeRetriever(), llm=llm, min_score=0.05)
    admin_secret = "token-stats-test-999"
    cfg = Settings(_env_file=None, gemini_api_key=None, admin_token=admin_secret)
    app = create_app(
        pipeline=pipeline,
        settings=cfg,
        feedback_path=tmp_path / "feedback.jsonl",
        rate_limiter=RateLimiter(max_requests=50, window_seconds=60.0),
    )

    secret_q1 = "BiMatCauHoi_987654 GPA Xuất sắc là bao nhiêu?"
    secret_oos = "Thời tiết hôm nay ở Hà Nội thế nào?"
    secret_stream_q = "StreamCauHoi_123456 điều kiện xét tốt nghiệp?"
    secret_comment = "GopYBiMat_555 không được lộ trong /stats"

    with TestClient(app) as client:
        # 1) Normal answered /chat
        r1 = client.post("/chat", json={"question": secret_q1})
        assert r1.status_code == 200
        assert r1.json()["refused"] is False

        # 2) Out-of-scope refusal /chat
        r2 = client.post("/chat", json={"question": secret_oos})
        assert r2.status_code == 200
        assert r2.json()["refused"] is True

        # 3) Normal SSE /chat/stream
        r3 = client.post("/chat/stream", json={"question": secret_stream_q})
        assert r3.status_code == 200
        assert "event: done" in r3.text

        # 4) /chat LLMError (503)
        llm.fail_next = True
        r4 = client.post("/chat", json={"question": "Câu hỏi gây lỗi 503?"})
        assert r4.status_code == 503

        # 5) /chat/stream pre-stream LLMError (503) & mid-stream LLMError
        llm.fail_next = True
        r5_pre = client.post("/chat/stream", json={"question": "Câu hỏi lỗi pre-stream?"})
        assert r5_pre.status_code == 503

        llm.fail_mid_stream = True
        r5 = client.post("/chat/stream", json={"question": "Câu hỏi lỗi giữa stream?"})
        assert r5.status_code == 200
        assert "event: error" in r5.text

        # 6) Feedback up & down
        f1 = client.post("/feedback", json={"message_id": "m1", "rating": "up", "consent": False})
        assert f1.status_code == 200
        f2 = client.post(
            "/feedback",
            json={
                "message_id": "m2",
                "rating": "down",
                "comment": secret_comment,
                "consent": True,
            },
        )
        assert f2.status_code == 200

        stats_resp = client.get("/stats", headers={"X-Admin-Token": admin_secret})

    assert stats_resp.status_code == 200
    body = stats_resp.json()
    assert set(body.keys()) == {
        "requests_total",
        "refusals_total",
        "llm_errors_total",
        "latency_p50_s",
        "latency_p95_s",
        "feedback_up",
        "feedback_down",
    }
    assert body["requests_total"] == 6
    assert body["refusals_total"] == 1
    assert body["llm_errors_total"] == 3
    assert body["feedback_up"] == 1
    assert body["feedback_down"] == 1
    assert isinstance(body["latency_p50_s"], float) and body["latency_p50_s"] >= 0.0
    assert isinstance(body["latency_p95_s"], float)
    assert body["latency_p95_s"] >= body["latency_p50_s"]

    raw_text = stats_resp.text
    for forbidden in (
        secret_q1,
        "BiMatCauHoi_987654",
        secret_oos,
        secret_stream_q,
        "StreamCauHoi_123456",
        secret_comment,
        "GopYBiMat_555",
        admin_secret,
    ):
        assert forbidden not in raw_text


def test_stats_collector_bounds_latency_samples_and_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="max_latency_samples"):
        StatsCollector(max_latency_samples=0)
    with pytest.raises(ValueError, match="max_latency_samples"):
        StatsCollector(max_latency_samples=True)

    collector = StatsCollector(max_latency_samples=3)
    empty = collector.snapshot()
    assert empty.latency_p50_s is None
    assert empty.latency_p95_s is None

    # Record 5 samples: oldest 2 (10.0, 20.0) are evicted, leaving [1.0, 2.0, 3.0].
    for lat in (10.0, 20.0, 1.0, 2.0, 3.0):
        collector.record_chat(refused=False, latency_s=lat)

    snap = collector.snapshot()
    assert snap.requests_total == 5
    assert snap.latency_p50_s == pytest.approx(2.0)
    assert snap.latency_p95_s == pytest.approx(3.0)

    with pytest.raises(ValueError, match="rating"):
        collector.record_feedback("neutral")  # type: ignore[arg-type]
