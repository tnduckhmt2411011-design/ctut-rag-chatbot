from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import (
    DailyChatLimiter,
    RateLimiter,
    create_app,
)
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk
from ctut_rag.tools.rules import Band, GradingRules


def _sample_chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id="qc:0",
            doc_id="qc",
            text="Điều 9: Điểm A+ quy đổi 4.0 theo QĐ 336/2025.",
            title="Quy chế đào tạo",
            article="Điều 9",
            page=10,
            effective=True,
        ),
        score=0.92,
    )


def _rules() -> GradingRules:
    return GradingRules(
        source_doc_id="synthetic-doc",
        article="Điều 9",
        cohort_applicable="Test",
        verified=True,
        bands=[Band(min_score=0.0, letter="F", point4=0.0)],
        classification=[(0.0, "Kém")],
        excluded_categories=[],
        retake_policy="highest",
    )


class _StubRetriever:
    def retrieve(self, query: str, k: int = 30, cohort: int | None = None) -> list[RetrievedChunk]:
        del query, k, cohort
        return [_sample_chunk()]


class _StubLLM:
    @property
    def model_id(self) -> str:
        return "fake/beta-llm"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del messages, tools
        return LLMResponse(
            text="Theo quy chế [1].",
            tool_calls=[],
            latency_s=0.01,
            input_tokens=5,
            output_tokens=5,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        yield "Theo quy chế [1]."


def test_root_route_returns_200_even_when_rate_limited() -> None:
    pipe = RagPipeline(retriever=_StubRetriever(), llm=_StubLLM(), min_score=0.05)
    app = create_app(
        pipeline=pipe,
        rate_limiter=RateLimiter(max_requests=1, window_seconds=60.0),
    )
    with TestClient(app) as client:
        assert client.post("/chat", json={"question": "Câu 1?"}).status_code == 200
        assert client.post("/chat", json={"question": "Câu 2?"}).status_code == 429
        root = client.get("/")
        assert root.status_code == 200
        assert root.json()["status"] == "ok"


def test_duplicate_xff_headers_and_trusted_proxy_hops() -> None:
    pipe = RagPipeline(retriever=_StubRetriever(), llm=_StubLLM(), min_score=0.05)
    cfg = Settings(_env_file=None, trust_proxy=True, trusted_proxy_hops=1)
    app = create_app(
        pipeline=pipe,
        settings=cfg,
        rate_limiter=RateLimiter(max_requests=2, window_seconds=60.0),
    )
    with TestClient(app) as client:
        # Attacker spoofs leftmost IP via a separate duplicate X-Forwarded-For header;
        # proxy appends real client IP 203.0.113.9 in a second header.
        for idx in range(2):
            r = client.post(
                "/chat",
                json={"question": f"Hỏi {idx}?"},
                headers=[
                    ("x-forwarded-for", f"198.51.100.{idx + 1}"),
                    ("x-forwarded-for", "203.0.113.9"),
                ],
            )
            assert r.status_code == 200
        r_blocked = client.post(
            "/chat",
            json={"question": "Hỏi 3?"},
            headers=[
                ("x-forwarded-for", "198.51.100.99"),
                ("x-forwarded-for", "203.0.113.9"),
            ],
        )
        assert r_blocked.status_code == 429

        # Different real client IP appended by proxy stays allowed.
        r_other = client.post(
            "/chat",
            json={"question": "Hỏi 4?"},
            headers=[
                ("x-forwarded-for", "198.51.100.99"),
                ("x-forwarded-for", "203.0.113.25"),
            ],
        )
        assert r_other.status_code == 200

    # trusted_proxy_hops=2 selects second-from-right valid IP.
    cfg_hops2 = Settings(_env_file=None, trust_proxy=True, trusted_proxy_hops=2)
    app_hops2 = create_app(
        pipeline=pipe,
        settings=cfg_hops2,
        rate_limiter=RateLimiter(max_requests=1, window_seconds=60.0),
    )
    with TestClient(app_hops2) as client:
        assert (
            client.post(
                "/chat",
                json={"question": "Q?"},
                headers=[("x-forwarded-for", "1.1.1.1, 203.0.113.7, 10.0.0.1")],
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/chat",
                json={"question": "Q?"},
                headers=[("x-forwarded-for", "9.9.9.9, 203.0.113.7, 10.0.0.2")],
            ).status_code
            == 429
        )


def test_daily_chat_limiter_enforces_utc7_cap_and_retry_after() -> None:
    tz7 = timezone(timedelta(hours=7))
    now_dt = datetime(2026, 12, 25, 23, 59, 50, tzinfo=tz7)
    daily = DailyChatLimiter(max_requests=2, now_fn=lambda: now_dt)
    pipe = RagPipeline(retriever=_StubRetriever(), llm=_StubLLM(), min_score=0.05)
    cfg = Settings(_env_file=None, admin_token="adm-1")
    app = create_app(
        pipeline=pipe,
        settings=cfg,
        rules=_rules(),
        rate_limiter=RateLimiter(max_requests=1, window_seconds=60.0),
        daily_chat_limiter=daily,
    )

    with TestClient(app) as client:
        assert client.post("/chat", json={"question": "Q1?"}).status_code == 200
        # Per-IP 429 MUST NOT consume daily quota.
        assert client.post("/chat", json={"question": "Q-spam?"}).status_code == 429
        assert daily.snapshot()["daily_chat_used"] == 1

    # Invalid 422 payloads MUST NOT consume daily quota on either endpoint.
    fresh_daily = DailyChatLimiter(max_requests=2, now_fn=lambda: now_dt)
    app_422 = create_app(
        pipeline=pipe,
        settings=cfg,
        rules=_rules(),
        rate_limiter=RateLimiter(max_requests=20, window_seconds=60.0),
        daily_chat_limiter=fresh_daily,
    )
    with TestClient(app_422) as client:
        assert client.post("/chat", json={}).status_code == 422
        assert client.post("/chat/stream", json={}).status_code == 422
        assert fresh_daily.snapshot()["daily_chat_used"] == 0

    # Raise per-IP limit to exercise hitting daily cap via /chat/stream.
    app_stream = create_app(
        pipeline=pipe,
        settings=cfg,
        rules=_rules(),
        rate_limiter=RateLimiter(max_requests=20, window_seconds=60.0),
        daily_chat_limiter=daily,
    )
    with TestClient(app_stream) as client:
        r_ok = client.post("/chat/stream", json={"question": "Q2?"})
        assert r_ok.status_code == 200
        assert "no-transform" in r_ok.headers.get("cache-control", "")

        r_cap_chat = client.post("/chat", json={"question": "Q3?"})
        assert r_cap_chat.status_code == 429
        assert int(r_cap_chat.headers["retry-after"]) == 10
        assert "Tính GPA" in r_cap_chat.json()["detail"]

        r_cap_stream = client.post("/chat/stream", json={"question": "Q4?"})
        assert r_cap_stream.status_code == 429
        assert int(r_cap_stream.headers["retry-after"]) == 10

        # Non-chat endpoints stay available while daily chat cap is exhausted.
        assert client.get("/").status_code == 200
        assert client.get("/health").status_code == 200
        assert (
            client.post(
                "/tools/gpa",
                json={"courses": [{"name": "Toán", "credits": 3, "score10": 8.0}]},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/feedback",
                json={"message_id": "m1", "rating": "up", "consent": False},
            ).status_code
            == 200
        )

        # Roll past midnight UTC+7 -> counter resets automatically.
        now_dt = datetime(2026, 12, 26, 0, 0, 1, tzinfo=tz7)
        assert client.post("/chat", json={"question": "Q-next-day?"}).status_code == 200
        assert daily.snapshot() == {
            "daily_chat_used": 1,
            "daily_chat_limit": 2,
            "daily_chat_date": "2026-12-26",
        }

    # max_requests=0 disables daily limit; bool/negative rejected.
    unlimited = DailyChatLimiter(max_requests=0, now_fn=lambda: datetime.now(UTC))
    for _ in range(5):
        assert unlimited.allow() == (True, 0)
    with pytest.raises(ValueError, match="max_requests"):
        DailyChatLimiter(max_requests=-1)
    with pytest.raises(ValueError, match="max_requests"):
        DailyChatLimiter(max_requests=True)  # type: ignore[arg-type]

    # UTC-aware rollover (16:59:59.9 UTC == 23:59:59.9 UTC+7 -> retry_after == 1; 17:00 UTC resets)
    utc_now = datetime(2026, 12, 25, 16, 59, 59, 900000, tzinfo=UTC)
    utc_limiter = DailyChatLimiter(max_requests=1, now_fn=lambda: utc_now)
    assert utc_limiter.allow() == (True, 0)
    assert utc_limiter.allow() == (False, 1)
    utc_now = datetime(2026, 12, 25, 17, 0, 0, tzinfo=UTC)
    assert utc_limiter.snapshot()["daily_chat_date"] == "2026-12-26"
    assert utc_limiter.snapshot()["daily_chat_used"] == 0

    # trusted_proxy_hops > len(valid_ips) falls back safely to valid_ips[0].
    cfg_hops5 = Settings(_env_file=None, trust_proxy=True, trusted_proxy_hops=5)
    app_hops5 = create_app(
        pipeline=pipe,
        settings=cfg_hops5,
        rate_limiter=RateLimiter(max_requests=1, window_seconds=60.0),
    )
    with TestClient(app_hops5) as client:
        assert (
            client.post(
                "/chat",
                json={"question": "Fallback?"},
                headers=[("x-forwarded-for", "203.0.113.88, 10.0.0.1")],
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/chat",
                json={"question": "Fallback 2?"},
                headers=[("x-forwarded-for", "203.0.113.88, 10.0.0.2")],
            ).status_code
            == 429
        )


def test_admin_status_and_flush_endpoints_and_stats_schema_preserved() -> None:
    pipe = RagPipeline(retriever=_StubRetriever(), llm=_StubLLM(), min_score=0.05)
    cfg = Settings(_env_file=None, admin_token="secret-adm")
    app = create_app(pipeline=pipe, settings=cfg)

    with TestClient(app) as client:
        for method, path in (
            ("GET", "/admin/status"),
            ("POST", "/admin/flush-feedback"),
            ("GET", "/stats"),
        ):
            r_miss = client.request(method, path)
            assert r_miss.status_code == 401
            assert r_miss.headers.get("cache-control") == "no-store"
            r_bad = client.request(method, path, headers={"X-Admin-Token": "wrong"})
            assert r_bad.status_code == 401
            assert r_bad.headers.get("cache-control") == "no-store"

        hdr = {"X-Admin-Token": "secret-adm"}
        st = client.get("/stats", headers=hdr)
        assert st.status_code == 200
        assert set(st.json().keys()) == {
            "requests_total",
            "refusals_total",
            "llm_errors_total",
            "latency_p50_s",
            "latency_p95_s",
            "feedback_up",
            "feedback_down",
        }

        adm = client.get("/admin/status", headers=hdr)
        assert adm.status_code == 200
        assert adm.headers.get("cache-control") == "no-store"
        body = adm.json()
        assert body["daily_chat_limit"] == 400
        assert body["daily_chat_used"] == 0
        assert body["feedback_sync_enabled"] is False
        assert body["feedback_pending_count"] == 0

        fl = client.post("/admin/flush-feedback", headers=hdr)
        assert fl.status_code == 200
        assert fl.headers.get("cache-control") == "no-store"
        assert fl.json() == {
            "enabled": False,
            "flushed_count": 0,
            "pending_count": 0,
            "last_error": None,
        }


def test_lifespan_refreshes_limiters_and_proxy_hops_from_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = Settings(
        _env_file=None,
        gemini_api_key="k-lifespan",
        qdrant_url=":memory:",
        index_dir=tmp_path,
        rerank_model=None,
        rate_limit_rpm=2,
        daily_chat_limit=3,
        trust_proxy=True,
        trusted_proxy_hops=2,
    )

    class _DummyEmbedder:
        model_name = "intfloat/multilingual-e5-small"

        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def __enter__(self) -> "_DummyEmbedder":
            return self

        def __exit__(self, *args: object) -> None:
            pass

    monkeypatch.setattr("ctut_rag.api.main.Embedder", _DummyEmbedder)
    app = create_app(settings=cfg)
    with TestClient(app):
        assert app.state.rate_limiter.max_requests == 2
        assert app.state.daily_chat_limiter.max_requests == 3
        assert app.state.trusted_proxy_hops == 2
