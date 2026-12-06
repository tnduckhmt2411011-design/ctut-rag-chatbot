import json
from pathlib import Path

from fastapi.testclient import TestClient

from ctut_rag.api.main import RateLimiter, create_app
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk


class _IdleRetriever:
    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, k, cohort
        return [
            RetrievedChunk(
                chunk=Chunk(id="doc:0", doc_id="doc", text="Nội dung", title="Quy chế"),
                score=0.9,
            )
        ]


class _IdleLLM:
    @property
    def model_id(self) -> str:
        return "fake/idle"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del messages, tools
        return LLMResponse(
            text="ok",
            tool_calls=[],
            latency_s=0.01,
            input_tokens=1,
            output_tokens=1,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]):  # type: ignore[no-untyped-def]
        del messages
        yield "ok"


def _make_app(tmp_path: Path, *, max_requests: int = 20) -> tuple[object, Path]:
    fb_file = tmp_path / "feedback.jsonl"
    pipeline = RagPipeline(retriever=_IdleRetriever(), llm=_IdleLLM(), min_score=0.05)
    app = create_app(
        pipeline=pipeline,
        feedback_path=fb_file,
        rate_limiter=RateLimiter(max_requests=max_requests, window_seconds=60.0),
    )
    return app, fb_file


def test_feedback_not_stored_without_consent(tmp_path: Path) -> None:
    app, fb_file = _make_app(tmp_path)
    with TestClient(app) as client:  # type: ignore[arg-type]
        resp = client.post(
            "/feedback",
            json={
                "message_id": "msg-001",
                "rating": "up",
                "comment": "Rất hữu ích",
                "consent": False,
            },
        )

    assert resp.status_code == 200
    assert resp.json() == {"recorded": False, "message_id": "msg-001"}
    assert not fb_file.exists()


def test_feedback_rejects_invalid_rating(tmp_path: Path) -> None:
    app, fb_file = _make_app(tmp_path)
    with TestClient(app) as client:  # type: ignore[arg-type]
        bad_rating = client.post(
            "/feedback",
            json={
                "message_id": "msg-002",
                "rating": "neutral",
                "comment": "Điểm 8.5 của em",
                "consent": True,
            },
        )
        bad_consent = client.post(
            "/feedback",
            json={
                "message_id": "msg-002",
                "rating": "down",
                "consent": "yes",
            },
        )

    assert bad_rating.status_code == 422
    assert bad_consent.status_code == 422
    for err in bad_rating.json()["detail"]:
        assert "input" not in err and "ctx" not in err
    assert "8.5" not in bad_rating.text
    assert not fb_file.exists()


def test_feedback_comment_is_redacted(tmp_path: Path) -> None:
    app, fb_file = _make_app(tmp_path)
    with TestClient(app) as client:  # type: ignore[arg-type]
        resp = client.post(
            "/feedback",
            json={
                "message_id": "msg-003",
                "rating": "down",
                "comment": (
                    "MSSV 2311005, email an@ctuet.edu.vn, SĐT 0912345678, "
                    "điểm môn Giải tích 1 đạt 8.5, 3 TC theo QĐ 336/2025."
                ),
                "consent": True,
            },
        )

    assert resp.status_code == 200
    assert resp.json() == {"recorded": True, "message_id": "msg-003"}
    assert fb_file.exists()
    lines = fb_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert set(row.keys()) == {"timestamp_utc", "message_id", "rating", "comment"}
    assert row["message_id"] == "msg-003"
    assert row["rating"] == "down"
    assert "2311005" not in row["comment"]
    assert "an@ctuet.edu.vn" not in row["comment"]
    assert "0912345678" not in row["comment"]
    assert "8.5" not in row["comment"]
    assert "3 TC" not in row["comment"]
    assert "336/2025" in row["comment"]


def test_feedback_rejects_extra_fields(tmp_path: Path) -> None:
    app, fb_file = _make_app(tmp_path)
    with TestClient(app) as client:  # type: ignore[arg-type]
        r1 = client.post(
            "/feedback",
            json={
                "message_id": "msg-004",
                "rating": "up",
                "consent": True,
                "question": "Không được phép gửi question",
            },
        )
        r2 = client.post(
            "/feedback",
            json={
                "message_id": "msg-005",
                "rating": "up",
                "consent": True,
                "tool_arguments": {"score10": 9.0},
            },
        )

    assert r1.status_code == 422
    assert r2.status_code == 422
    assert not fb_file.exists()


def test_feedback_respects_rate_limit(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path, max_requests=20)
    with TestClient(app) as client:  # type: ignore[arg-type]
        for idx in range(20):
            r = client.post(
                "/feedback",
                json={"message_id": f"msg-{idx}", "rating": "up", "consent": False},
            )
            assert r.status_code == 200
        blocked = client.post(
            "/feedback",
            json={"message_id": "msg-20", "rating": "up", "consent": False},
        )
    assert blocked.status_code == 429
