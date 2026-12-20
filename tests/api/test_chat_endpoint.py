import logging
from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import _to_source_responses, create_app, get_pipeline
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk, DocTier
from ctut_rag.llm.base import LLMError, LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.hybrid import DEFAULT_YEAR_MISMATCH_WEIGHT
from ctut_rag.retrieval.reranker import (
    DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC,
    DEFAULT_RERANK_SUPERSEDED_ORDERING,
    DEFAULT_RERANK_TIER_ORDERING,
    DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
)
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore


def _sample_chunk(
    chunk_id: str = "qc-2025:0",
    doc_id: str = "qc-2025",
    title: str = "Quy chế đào tạo trình độ đại học 2025",
    article: str | None = "Điều 10",
    page: int | None = 14,
    text: str = "Điều 10: Sinh viên có GPA từ 3.60 trở lên đạt loại Xuất sắc.",
    *,
    doc_type: str | None = None,
    doc_tier: DocTier = "primary",
    superseded_by: str | None = None,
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
            doc_type=doc_type,
            doc_tier=doc_tier,
            superseded_by=superseded_by,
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
        _sample_chunk(doc_type="quy_che"),
        _sample_chunk(
            chunk_id="hd-2025:0",
            doc_id="hd-2025",
            title="Hướng dẫn xét khen thưởng 2025",
            article="Điều 3",
            page=5,
            text="Điều 3: Mức khen thưởng cuối năm học.",
            doc_type="huong_dan",
            doc_tier="handbook",
            superseded_by="hd-2026",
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
                "cohort": 2025,
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"answer", "sources", "refused", "session_id"}
    assert isinstance(body["session_id"], str) and len(body["session_id"]) >= 16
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
            "issued_date",
            "doc_type",
            "doc_tier",
            "freshness",
            "superseded_by",
        }
    assert body["sources"][0]["doc_id"] == "qc-2025"
    assert body["sources"][0]["cited"] is False
    assert body["sources"][0]["issued_date"] == "2025-04-03"
    assert body["sources"][0]["doc_type"] == "quy_che"
    assert body["sources"][0]["doc_tier"] == "primary"
    assert body["sources"][0]["freshness"] == "current"
    assert body["sources"][0]["superseded_by"] is None
    assert body["sources"][1]["doc_id"] == "hd-2025"
    assert body["sources"][1]["article"] == "Điều 3"
    assert body["sources"][1]["page"] == 5
    assert body["sources"][1]["cited"] is True
    assert body["sources"][1]["doc_type"] == "huong_dan"
    assert body["sources"][1]["doc_tier"] == "handbook"
    assert body["sources"][1]["freshness"] == "aging"
    assert body["sources"][1]["superseded_by"] == "hd-2026"
    assert retriever.calls == [("Mức khen thưởng được xét khi nào?", 5, 2025)]
    assert [m.role for m in llm.calls[0]] == ["system", "user"]


def test_to_source_responses_legacy_object_defaults() -> None:
    legacy = SimpleNamespace(
        doc_id="legacy-doc",
        title="Tài liệu cũ",
        article="Điều 1",
        page=2,
        source_url="https://ctuet.edu.vn/legacy.pdf",
        snippet="Nội dung.",
        cited=True,
    )
    responses = _to_source_responses([legacy])
    assert len(responses) == 1
    item = responses[0]
    assert item.issued_date is None
    assert item.doc_type is None
    assert item.doc_tier == "primary"
    assert item.freshness == "current"
    assert item.superseded_by is None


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
    from ctut_rag.api.session import SessionStore

    store = SessionStore(ttl_seconds=1800)
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(error=LLMError("upstream secret detail GEMINI_FAIL", status_code=503))
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline, session_store=store)

    with TestClient(app) as client:
        response = client.post("/chat", json={"question": "Học phí học kỳ này?"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Hệ thống đang quá tải, vui lòng thử lại sau."}
    # Failed turn must not allocate an orphan session or leak messages
    assert store.active_count == 0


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
                "question": "Em co diem Giai tich 8.5, MSSV 2100123",
                "cohort": "khong-hop-le-8.5-2100123",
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
    assert response.json() == {"status": "ok", "index_chunks": 0}


def test_chat_endpoint_rejects_client_supplied_history() -> None:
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


def test_chat_returns_server_issued_session_id() -> None:
    from ctut_rag.api.session import SessionStore

    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(reply="Theo quy chế [1].")
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    store = SessionStore(ttl_seconds=1800)
    app = create_app(pipeline=pipeline, session_store=store)

    with TestClient(app) as client:
        r1 = client.post("/chat", json={"question": "GPA Xuất sắc là bao nhiêu?"})
        assert r1.status_code == 200
        sid = r1.json()["session_id"]
        assert isinstance(sid, str) and len(sid) >= 16
        assert store.has_session(sid)

        r2 = client.post(
            "/chat",
            json={"question": "Còn loại Giỏi thì sao?", "session_id": sid},
        )
        assert r2.status_code == 200
        assert r2.json()["session_id"] == sid

    # Turn 2 triggered rewrite + answer with turn 1 history in messages
    assert len(llm.calls) == 3  # turn1 answer + turn2 rewrite + turn2 answer
    final_roles = [m.role for m in llm.calls[-1]]
    assert final_roles == ["system", "user", "assistant", "user"]
    assert len(store.get(sid)) == 4


def test_expired_sessions_purged_on_next_request() -> None:
    from ctut_rag.api.session import SessionStore

    now = 500.0
    store = SessionStore(ttl_seconds=60, clock=lambda: now)
    stale_sid = store.new_session()
    store.append(stale_sid, Message(role="user", content="Lịch sử cũ"))

    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(reply="Theo quy chế [1].")
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline, session_store=store)

    now = 600.0  # past TTL
    with TestClient(app) as client:
        resp = client.post(
            "/chat",
            json={"question": "Học phí kỳ này?", "session_id": stale_sid},
        )

    assert resp.status_code == 200
    new_sid = resp.json()["session_id"]
    assert new_sid != stale_sid
    assert store.has_session(stale_sid) is False
    assert store.has_session(new_sid) is True
    assert store.active_count == 1
    assert len(llm.calls) == 1  # fresh history -> no rewrite call


def test_unknown_session_id_starts_fresh_history() -> None:
    from ctut_rag.api.session import SessionStore

    store = SessionStore(ttl_seconds=1800)
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(reply="Theo quy chế [1].")
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline, session_store=store)

    with TestClient(app) as client:
        resp = client.post(
            "/chat",
            json={"question": "Hỏi quy chế?", "session_id": "unknown-client-id-123"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] != "unknown-client-id-123"
    assert store.has_session("unknown-client-id-123") is False
    assert store.has_session(body["session_id"]) is True
    assert len(llm.calls) == 1  # fresh history -> no rewrite call
    assert [m.role for m in llm.calls[0]] == ["system", "user"]


def test_chat_issues_new_session_if_ttl_expires_during_answer() -> None:
    from ctut_rag.api.session import SessionStore

    now = 1000.0
    store = SessionStore(ttl_seconds=60, clock=lambda: now)
    original_sid = store.new_session()
    store.append(original_sid, Message(role="user", content="Hỏi trước"))
    store.append(original_sid, Message(role="assistant", content="Đáp trước"))

    class _ClockAdvancingLLM(FakeLLM):
        def generate(
            self,
            messages: list[Message],
            tools: list[ToolSpec] | None = None,
        ) -> LLMResponse:
            nonlocal now
            now = 1065.0  # session expires while LLM is running
            return super().generate(messages, tools=tools)

    pipeline = RagPipeline(
        retriever=FakeRetriever([_sample_chunk()]),
        llm=_ClockAdvancingLLM(reply="Trả lời [1]."),
        min_score=0.80,
        top_k=5,
    )
    app = create_app(pipeline=pipeline, session_store=store)

    with TestClient(app) as client:
        resp = client.post("/chat", json={"question": "Hỏi nối tiếp?", "session_id": original_sid})

    assert resp.status_code == 200
    returned_sid = resp.json()["session_id"]
    assert returned_sid != original_sid
    assert store.has_session(original_sid) is False
    assert len(store.get(returned_sid)) == 2


def test_lifespan_fails_fast_without_disk_side_effects_when_abbreviations_invalid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _broken_abbr() -> dict[str, str]:
        raise ValueError("abbreviations broken")

    monkeypatch.setattr("ctut_rag.api.main.load_abbreviations", _broken_abbr)
    qdrant_dir = tmp_path / "qdrant"
    cfg = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        llm_backend="ollama",
        gemini_api_key=None,
    )
    with pytest.raises(ValueError, match="abbreviations broken"):
        with TestClient(create_app(settings=cfg)):
            pass
    assert not qdrant_dir.exists()
    assert not (tmp_path / "embed_cache").exists()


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
        assert resp.json() == {"status": "ok", "index_chunks": 0}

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


def test_lifespan_wires_hybrid_and_reranker_and_closes_reranker_on_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ctut_rag.retrieval.hybrid import HybridRetriever
    from ctut_rag.retrieval.index_io import (
        compute_file_sha256,
        write_chunks,
        write_qdrant_sync,
    )

    sample = _sample_chunk().chunk
    write_chunks([sample], tmp_path)
    write_qdrant_sync(tmp_path, compute_file_sha256(tmp_path / "chunks.jsonl"))
    qdrant_dir = tmp_path / "qdrant"
    with VectorStore(str(qdrant_dir)) as store:
        store.upsert([sample], [[1.0, 0.0, 0.0]])

    embedder_threads: list[int | None] = []
    reranker_events: list[str] = []
    reranker_ordering: list[dict[str, object]] = []

    class _StubEmbedder:
        def __init__(
            self,
            model_name: str,
            cache_dir: Path | None = None,
            *,
            torch_threads: int | None = None,
        ) -> None:
            del model_name, cache_dir
            embedder_threads.append(torch_threads)

        def __enter__(self) -> "_StubEmbedder":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def embed_query(self, query: str) -> list[float]:
            del query
            return [1.0, 0.0, 0.0]

    class _StubReranker:
        def __init__(
            self,
            model_name: str,
            *,
            torch_threads: int | None = None,
            tier_ordering_weights: Mapping[str, float] | None = None,
            superseded_ordering_weight: float = 1.0,
            year_mismatch_ordering_weight: float = DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
            enable_year_aware_ordering: bool = False,
            max_handbook_chunks_per_doc: int | None = None,
        ) -> None:
            reranker_events.append(f"init:{model_name}:{torch_threads}")
            reranker_ordering.append(
                {
                    "tier_ordering_weights": tier_ordering_weights,
                    "superseded_ordering_weight": superseded_ordering_weight,
                    "year_mismatch_ordering_weight": year_mismatch_ordering_weight,
                    "enable_year_aware_ordering": enable_year_aware_ordering,
                    "max_handbook_chunks_per_doc": max_handbook_chunks_per_doc,
                }
            )

        def __enter__(self) -> "_StubReranker":
            return self

        def __exit__(self, *args: object) -> None:
            reranker_events.append("closed")

        def rerank(
            self,
            query: str,
            candidates: list[RetrievedChunk],
            top_n: int = 5,
        ) -> list[RetrievedChunk]:
            del query
            return [RetrievedChunk(chunk=c.chunk, score=0.92) for c in candidates[:top_n]]

    monkeypatch.setattr("ctut_rag.api.main.Embedder", _StubEmbedder)
    monkeypatch.setattr("ctut_rag.api.main.CrossEncoderReranker", _StubReranker)
    monkeypatch.setattr(
        "ctut_rag.api.main.make_client",
        lambda _cfg: FakeLLM(reply="GPA từ 3.60 đạt loại Xuất sắc [1]."),
    )

    cfg = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        llm_backend="ollama",
        gemini_api_key=None,
    )
    app = create_app(settings=cfg)

    with TestClient(app) as client:
        assert isinstance(app.state.pipeline.retriever, HybridRetriever)
        assert app.state.pipeline.retriever.enable_year_boost is True
        assert (
            app.state.pipeline.retriever.year_mismatch_weight == DEFAULT_YEAR_MISMATCH_WEIGHT
        )
        assert app.state.pipeline.reranker is not None
        assert app.state.pipeline.abbreviations.get("ĐKHP") == "đăng ký học phần"
        assert (tmp_path / "bm25_tokens.json").is_file()
        resp = client.post("/chat", json={"question": "GPA Xuất sắc là bao nhiêu?", "cohort": 2025})
        assert resp.status_code == 200
        body = resp.json()
        assert body["refused"] is False
        assert "[1]" in body["answer"]

    assert embedder_threads == [4]
    assert reranker_events == [
        "init:cross-encoder/mmarco-mMiniLMv2-L12-H384-v1:4",
        "closed",
    ]
    assert reranker_ordering == [
        {
            "tier_ordering_weights": DEFAULT_RERANK_TIER_ORDERING,
            "superseded_ordering_weight": DEFAULT_RERANK_SUPERSEDED_ORDERING,
            "year_mismatch_ordering_weight": DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
            "enable_year_aware_ordering": True,
            "max_handbook_chunks_per_doc": DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC,
        }
    ]


def test_lifespan_with_rerank_model_none_answers_and_guards_explicit_min_score(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ctut_rag.generation.pipeline import DenseRetriever
    from ctut_rag.retrieval.hybrid import HybridRetriever
    from ctut_rag.retrieval.index_io import (
        compute_file_sha256,
        write_chunks,
        write_qdrant_sync,
    )

    sample = _sample_chunk().chunk

    class _StubEmbedder:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs

        def __enter__(self) -> "_StubEmbedder":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def embed_query(self, query: str) -> list[float]:
            del query
            return [1.0, 0.0, 0.0]

    monkeypatch.setattr("ctut_rag.api.main.Embedder", _StubEmbedder)
    monkeypatch.setattr(
        "ctut_rag.api.main.make_client",
        lambda _cfg: FakeLLM(reply="Theo quy chế [1], GPA Xuất sắc từ 3.60."),
    )

    # Case 1: chunks.jsonl present + RERANK_MODEL=none (default min_score) must NOT refuse 100%
    idx_with_chunks = tmp_path / "with_chunks"
    qdrant_with = idx_with_chunks / "qdrant"
    write_chunks([sample], idx_with_chunks)
    write_qdrant_sync(idx_with_chunks, compute_file_sha256(idx_with_chunks / "chunks.jsonl"))
    with VectorStore(str(qdrant_with)) as store:
        store.upsert([sample], [[1.0, 0.0, 0.0]])

    cfg_default = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_with),
        index_dir=idx_with_chunks,
        llm_backend="ollama",
        gemini_api_key=None,
        rerank_model="none",
    )
    app_default = create_app(settings=cfg_default)
    with TestClient(app_default) as client:
        assert isinstance(app_default.state.pipeline.retriever, HybridRetriever)
        assert app_default.state.pipeline.reranker is None
        resp = client.post("/chat", json={"question": "GPA Xuất sắc?", "cohort": 2025})
        assert resp.status_code == 200
        assert resp.json()["refused"] is False

    # Case 2: chunks.jsonl present + RERANK_MODEL=none + explicit min_score > 2/61 fails fast
    # and suggests floor bound <= 0.0327 (never self-contradictory <= 0.0328)
    cfg_bad = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_with),
        index_dir=idx_with_chunks,
        llm_backend="ollama",
        gemini_api_key=None,
        rerank_model="none",
        min_score=0.0328,
    )
    with pytest.raises(ValueError, match=r"<= 0\.0327"):
        with TestClient(create_app(settings=cfg_bad)):
            pass

    # Case 3: chunks.jsonl absent + RERANK_MODEL=none uses DenseRetriever directly (cosine scale)
    idx_no_chunks = tmp_path / "no_chunks"
    qdrant_no = idx_no_chunks / "qdrant"
    with VectorStore(str(qdrant_no)) as store:
        store.upsert([sample], [[1.0, 0.0, 0.0]])

    cfg_dense = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_no),
        index_dir=idx_no_chunks,
        llm_backend="ollama",
        gemini_api_key=None,
        rerank_model="none",
        min_score=0.05,
    )
    app_dense = create_app(settings=cfg_dense)
    with TestClient(app_dense) as client:
        assert isinstance(app_dense.state.pipeline.retriever, DenseRetriever)
        resp = client.post("/chat", json={"question": "GPA Xuất sắc?", "cohort": 2025})
        assert resp.status_code == 200
        assert resp.json()["refused"] is False


def test_chat_logs_sanitized_llm_error_diagnostic(caplog: pytest.LogCaptureFixture) -> None:
    secret = "AIza-TEST-SECRET-999"
    cfg = Settings(_env_file=None, gemini_api_key=secret)
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(
        error=LLMError(
            f"upstream fail key={secret} email=sv@ctuet.edu.vn MSSV 2311005",
            status_code=503,
        )
    )
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline, settings=cfg)

    with caplog.at_level(logging.WARNING, logger="ctut_rag.api.main"):
        with TestClient(app) as client:
            response = client.post("/chat", json={"question": "Học phí học kỳ này?"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Hệ thống đang quá tải, vui lòng thử lại sau."}
    assert "/chat" in caplog.text
    assert "status=503" in caplog.text
    assert secret not in caplog.text
    assert "sv@ctuet.edu.vn" not in caplog.text
    assert "2311005" not in caplog.text


def test_chat_logs_redact_openai_compat_api_key_and_bearer_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cfg = Settings(
        _env_file=None,
        gemini_api_key="AIza-GEM-111",
        openai_compat_api_key="oc-secret-222222",
    )
    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM(
        error=LLMError(
            "fail oc-secret-222222 AIza-GEM-111 Authorization: Bearer tok-leak-333",
            status_code=503,
        )
    )
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline, settings=cfg)

    with caplog.at_level(logging.WARNING, logger="ctut_rag.api.main"):
        with TestClient(app) as client:
            response = client.post("/chat", json={"question": "Học phí học kỳ này?"})

    assert response.status_code == 503
    assert "oc-secret-222222" not in caplog.text
    assert "AIza-GEM-111" not in caplog.text
    assert "tok-leak-333" not in caplog.text


def test_create_app_default_settings_do_not_inherit_host_openai_compat_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "host-secret-999")
    captured_kwargs: list[dict[str, object]] = []
    real_settings = Settings

    def _spy_settings(*args: object, **kwargs: object) -> Settings:
        captured_kwargs.append(dict(kwargs))
        return real_settings(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("ctut_rag.api.main.Settings", _spy_settings)

    retriever = FakeRetriever([_sample_chunk()])
    llm = FakeLLM()
    pipeline = RagPipeline(retriever=retriever, llm=llm, min_score=0.80, top_k=5)
    app = create_app(pipeline=pipeline)

    assert captured_kwargs
    assert "openai_compat_api_key" in captured_kwargs[0]
    assert captured_kwargs[0]["openai_compat_api_key"] is None
    assert app.state.runtime_settings.openai_compat_api_key is None
