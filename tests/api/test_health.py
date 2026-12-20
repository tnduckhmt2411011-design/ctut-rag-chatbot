from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import create_app
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.index_io import write_chunks, write_index_meta
from ctut_rag.retrieval.reranker import DEFAULT_RERANK_YEAR_MISMATCH_ORDERING
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore


def _make_chunk(idx: int) -> Chunk:
    return Chunk(
        id=f"qc-2025:{idx}",
        doc_id="qc-2025",
        text=f"Điều {idx + 1}: Quy định đào tạo sinh viên CTUT khóa 2025.",
        title="Quy chế đào tạo 2025",
        article=f"Điều {idx + 1}",
        page=idx + 1,
        effective=True,
        issued_date=date(2025, 4, 3),
        source_url="https://ctuet.edu.vn/qc-2025.pdf",
        cohort_from=2025,
        cohort_to=None,
    )


class _DummyRetriever:
    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, k, cohort
        return []


class _DummyLLM:
    @property
    def model_id(self) -> str:
        return "fake/health-llm"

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

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        yield "ok"


def test_health_reports_index_size() -> None:
    store = VectorStore(":memory:")
    chunks = [_make_chunk(0), _make_chunk(1)]
    store.upsert(chunks, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])

    pipeline = RagPipeline(retriever=_DummyRetriever(), llm=_DummyLLM(), min_score=0.05)
    app_with_store = create_app(pipeline=pipeline, vector_store=store)
    with TestClient(app_with_store) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "index_chunks": 2}

    app_empty = create_app(pipeline=pipeline)
    with TestClient(app_empty) as client:
        resp_empty = client.get("/health")
    assert resp_empty.status_code == 200
    assert resp_empty.json() == {"status": "ok", "index_chunks": 0}


def test_startup_restores_index_when_store_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunks = [_make_chunk(0), _make_chunk(1)]
    write_chunks(chunks, tmp_path)
    write_index_meta({"embed_model": "intfloat/multilingual-e5-small", "dim": 3}, tmp_path)

    embed_calls: list[int] = []

    class _StubEmbedder:
        def __init__(
            self,
            model_name: str,
            cache_dir: Path | None = None,
            *,
            torch_threads: int | None = None,
        ) -> None:
            del cache_dir, torch_threads
            self.model_name = model_name

        def __enter__(self) -> "_StubEmbedder":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def embed(self, texts: list[str]) -> list[list[float]]:
            embed_calls.append(len(texts))
            return [[1.0, 0.0, 0.0] for _ in texts]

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
            del (
                model_name,
                torch_threads,
                tier_ordering_weights,
                superseded_ordering_weight,
                year_mismatch_ordering_weight,
                enable_year_aware_ordering,
                max_handbook_chunks_per_doc,
            )

        def __enter__(self) -> "_StubReranker":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def rerank(
            self,
            query: str,
            candidates: list[RetrievedChunk],
            top_n: int = 5,
        ) -> list[RetrievedChunk]:
            del query
            return candidates[:top_n]

    monkeypatch.setattr("ctut_rag.api.main.Embedder", _StubEmbedder)
    monkeypatch.setattr("ctut_rag.api.main.CrossEncoderReranker", _StubReranker)
    monkeypatch.setattr("ctut_rag.api.main.make_client", lambda _cfg: _DummyLLM())

    qdrant_dir = tmp_path / "qdrant"
    cfg = Settings(
        _env_file=None,
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        llm_backend="ollama",
        gemini_api_key=None,
    )

    # First startup: Qdrant store is empty -> restore_index embeds and upserts chunks.
    app = create_app(settings=cfg)
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "index_chunks": 2}

    assert embed_calls == [2]

    # Second startup: Qdrant already holds matching count and dim -> no re-embed needed.
    app_second = create_app(settings=cfg)
    with TestClient(app_second) as client:
        resp_second = client.get("/health")
        assert resp_second.status_code == 200
        assert resp_second.json() == {"status": "ok", "index_chunks": 2}

    assert embed_calls == [2]
