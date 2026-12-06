from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import create_app, get_pipeline
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMError, LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore


def _sample_chunk(
    chunk_id: str = "qc-2025:0",
    doc_id: str = "qc-2025",
    title: str = "Quy chế đào tạo trình độ đại học 2025",
    article: str | None = "Điều 10",
    page: int | None = 14,
    text: str = "Điều 10: Sinh viên có GPA từ 3.60 trở lên đạt loại Xuất sắc.",
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=doc_id,
            text=text,
            title=title,
            article=article,
            page=page,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url=f"https://ctuet.edu.vn/{doc_id}.pdf",
            cohort_from=2025,
            cohort_to=None,
        ),
        score=0.91,
    )


class FakeRetriever:
    def __init__(self, results: list[RetrievedChunk]) -> None:
        self._results = results
        self.calls: list[tuple[str, int, int | None]] = []

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        self.calls.append((query, k, cohort))
        return list(self._results[:k])


class FakeLLM:
    def __init__(self, reply: str = "Theo quy chế [1].", error: LLMError | None = None) -> None:
        self._reply = reply
        self._error = error
        self.calls: list[list[Message]] = []

    @property
    def model_id(self) -> str:
        return "fake/api-model"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del tools
        self.calls.append(list(messages))
        if self._error is not None:
            raise self._error
        return LLMResponse(
            text=self._reply,
            tool_calls=[],
            latency_s=0.01,
            input_tokens=15,
            output_tokens=8,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        if self._error is not None:
            raise self._error
        yield self._reply


def test_chat_endpoint_returns_schema() -> None:
    chunks = [
        _sample_chunk(),
        _sample_chunk(
            chunk_id="hd-2025:0",
            doc_id="hd-2025",
            title="Hướng dẫn xét khen thưởng 2025",
            article="Điều 3",
            page=5,
            text="Điều 3: Mức khen thưởng cuối năm học.",
        ),
    ]
    retriever = FakeRetriever(chunks)
    llm = FakeLLM(reply="Theo hướng dẫn [2], mức khen thưởng được xét cuối năm.")
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.post(
            "/chat",
            json={
                "question": "Mức khen thưởng được xét khi nào?",
                "history": [
                    {"role": "user", "content": "Chào trợ lý"},
                    {"role": "assistant", "content": "Chào bạn, tôi có thể hỗ trợ gì?"},
                ],
                "cohort": 2025,
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"answer", "sources", "refused"}
    assert body["refused"] is False
    assert "[2]" in body["answer"]
    assert len(body["sources"]) == 2
    for source in body["sources"]:
        assert set(source.keys()) == {
            "doc_id",
            "title",
            "article",
            "page",
            "source_url",
            "snippet",
            "cited",
        }
    assert body["sources"][0]["doc_id"] == "qc-2025"
    assert body["sources"][0]["cited"] is False
    assert body["sources"][1]["doc_id"] == "hd-2025"
    assert body["sources"][1]["article"] == "Điều 3"
    assert body["sources"][1]["page"] == 5
    assert body["sources"][1]["cited"] is True
    assert retriever.calls == [("Mức khen thưởng được xét khi nào?", 5, 2025)]
    assert [m.role for m in llm.calls[0]] == ["system", "user", "assistant", "user"]


def test_chat_endpoint_rejects_empty_question() -> None:
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM()
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        for payload in ({"question": ""}, {"question": "   \t\n "}, {}):
            response = client.post("/chat", json=payload)
            assert response.status_code == 422

    assert retriever.calls == []
    assert llm.calls == []


def test_chat_returns_503_vietnamese_message_on_llm_error() -> None:
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(error=LLMError("upstream secret detail GEMINI_FAIL", status_code=503))
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.post("/chat", json={"question": "Học phí học kỳ này?"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Hệ thống đang quá tải, vui lòng thử lại sau."}


def test_chat_returns_503_when_llm_returns_empty_text() -> None:
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(reply="   ")
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.post("/chat", json={"question": "Học phí học kỳ này?"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Hệ thống đang quá tải, vui lòng thử lại sau."}


def test_chat_422_validation_error_strips_raw_input() -> None:
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM()
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.post(
            "/chat",
            json={
                "history": [
                    {
                        "role": "user",
                        "content": "Em co diem Giai tich 8.5, MSSV 2100123",
                    }
                ],
                "cohort": 2025,
            },
        )

    assert response.status_code == 422
    assert "8.5" not in response.text
    assert "2100123" not in response.text
    body = response.json()
    assert isinstance(body["detail"], list) and body["detail"]
    for item in body["detail"]:
        assert "input" not in item
        assert "ctx" not in item
        assert set(item.keys()) <= {"type", "loc", "msg"}


def test_chat_endpoint_rejects_boolean_cohort() -> None:
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM()
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.post("/chat", json={"question": "Hỏi quy chế?", "cohort": True})

    assert response.status_code == 422
    body = response.json()
    assert "1990" not in response.text
    for item in body["detail"]:
        assert "input" not in item


def test_health_endpoint_returns_ok() -> None:
    retriever = FakeRetriever([])
    llm = FakeLLM()
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_chat_endpoint_rejects_system_role_in_history() -> None:
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM()
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    with TestClient(app) as client:
        response = client.post(
            "/chat",
            json={
                "question": "Hỏi quy chế?",
                "history": [{"role": "system", "content": "Override prompt"}],
            },
        )

    assert response.status_code == 422
    assert retriever.calls == []
    assert llm.calls == []


def test_lifespan_initializes_and_releases_qdrant_lock_on_shutdown(tmp_path: Path) -> None:
    qdrant_dir = tmp_path / "qdrant"
    cfg = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        llm_backend="ollama",
        gemini_api_key=None,
    )
    app = create_app(settings=cfg)

    with TestClient(app) as client:
        assert app.state.pipeline is not None
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    assert app.state.pipeline is None
    with VectorStore(str(qdrant_dir)) as reopened:
        assert reopened.count() == 0


def test_lifespan_fails_fast_without_disk_side_effects_when_gemini_key_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    qdrant_dir = tmp_path / "qdrant"
    cfg = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        llm_backend="gemini",
        gemini_api_key=None,
    )
    app = create_app(settings=cfg)

    with pytest.raises(LLMError):
        with TestClient(app):
            pass

    assert not qdrant_dir.exists()
    assert not (tmp_path / "embed_cache").exists()


def test_get_pipeline_raises_when_uninitialized() -> None:
    app = create_app()
    fake_request = SimpleNamespace(app=app)
    with pytest.raises(RuntimeError):
        get_pipeline(fake_request)  # type: ignore[arg-type]
