import hashlib
import json
import math
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval._serde import record_to_chunk
from ctut_rag.retrieval.bm25 import Bm25Index, tokenize_vi
from ctut_rag.retrieval.hybrid import HybridRetriever, rrf_fuse
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore


class _WordHashingEmbedder:
    """Deterministic offline word-hashing embedder sharing accent-folded/compound tokens."""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim
        self.model_name = "fake/word-hash-128"

    def _encode_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in tokenize_vi(text):
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest, "little") % self.dim
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._encode_one(query)


class _MiniDenseRetriever:
    def __init__(self, embedder: _WordHashingEmbedder, store: VectorStore) -> None:
        self.embedder = embedder
        self.store = store

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        return self.store.search(
            self.embedder.embed_query(query),
            k=k,
            only_effective=True,
            cohort=cohort,
        )


def _rc(chunk_id: str, score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=f"Nội dung {chunk_id}",
            title="Tài liệu CTUT",
            effective=True,
            issued_date=date(2025, 4, 3),
        ),
        score=score,
    )


def _load_mini_corpus() -> list[Chunk]:
    path = Path(__file__).resolve().parents[1] / "fixtures" / "mini_corpus" / "chunks.jsonl"
    return [
        record_to_chunk(json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_rrf_prefers_items_in_both_rankings() -> None:
    dense = [_rc("only-dense:0", 0.95), _rc("both:0", 0.80)]
    bm25 = [_rc("only-bm25:0", 9.5), _rc("both:0", 7.2)]

    fused = rrf_fuse([dense, bm25], k=60)
    assert [item.chunk.id for item in fused] == ["both:0", "only-dense:0", "only-bm25:0"]
    assert fused[0].score == pytest.approx((1.0 / 62) + (1.0 / 62))
    assert fused[1].score == pytest.approx(1.0 / 61)


def test_rrf_dedupes_by_chunk_id() -> None:
    r1 = [_rc("dup:0", 0.9), _rc("dup:0", 0.8), _rc("other:0", 0.7)]
    r2 = [_rc("other:0", 5.0)]

    fused = rrf_fuse([r1, r2], k=60, top_n=5)
    ids = [item.chunk.id for item in fused]
    assert ids.count("dup:0") == 1
    assert ids.count("other:0") == 1
    # r1 kept best rank 1 for "dup:0" (1/61), while "other:0" appeared at rank 3 in r1?
    # Deduped rank in r1 puts "other:0" at rank 2 (1/62) + rank 1 in r2 (1/61) > 1/61!
    assert fused[0].chunk.id == "other:0"
    assert fused[1].score == pytest.approx(1.0 / 61)


def test_unaccented_query_retrieves_same_top1() -> None:
    chunks = _load_mini_corpus()
    embedder = _WordHashingEmbedder()
    bm25 = Bm25Index()
    bm25.build(chunks)

    with VectorStore(":memory:") as store:
        store.upsert(chunks, embedder.embed([c.text for c in chunks]))
        dense = _MiniDenseRetriever(embedder, store)
        hybrid = HybridRetriever(dense=dense, bm25=bm25)

        accented_hits = hybrid.retrieve("học phí", k=5)
        unaccented_hits = hybrid.retrieve("hoc phi", k=5)

    assert accented_hits and unaccented_hits
    assert accented_hits[0].chunk.id == "hp-425:0"
    assert unaccented_hits[0].chunk.id == accented_hits[0].chunk.id


def test_hybrid_respects_cohort_and_effective_filters() -> None:
    chunks = _load_mini_corpus()
    embedder = _WordHashingEmbedder()
    bm25 = Bm25Index()
    bm25.build(chunks)

    with VectorStore(":memory:") as store:
        store.upsert(chunks, embedder.embed([c.text for c in chunks]))
        dense = _MiniDenseRetriever(embedder, store)
        hybrid = HybridRetriever(dense=dense, bm25=bm25)

        k23_hits = hybrid.retrieve("quy chế đào tạo", k=6, cohort=2023)
        k23_ids = {item.chunk.id for item in k23_hits}
        assert "hb-old-2024:0" not in k23_ids
        assert "qc-336-k25:0" not in k23_ids
        assert "qc-400-k21:0" in k23_ids

        k25_hits = hybrid.retrieve("quy chế đào tạo", k=6, cohort=2025)
        k25_ids = {item.chunk.id for item in k25_hits}
        assert "hb-old-2024:0" not in k25_ids
        assert "qc-400-k21:0" not in k25_ids
        assert "qc-336-k25:0" in k25_ids


def test_import_order_has_no_circular_import() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", "import ctut_rag.generation; import ctut_rag.retrieval"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
