import hashlib
import json
import math
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk, DocTier
from ctut_rag.retrieval._serde import record_to_chunk
from ctut_rag.retrieval.bm25 import Bm25Index, tokenize_vi
from ctut_rag.retrieval.hybrid import (
    DEFAULT_SUPERSEDED_WEIGHT,
    DEFAULT_TIER_WEIGHTS,
    DEFAULT_YEAR_MISMATCH_WEIGHT,
    HybridRetriever,
    rrf_fuse,
)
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


def _rc(
    chunk_id: str,
    score: float = 0.5,
    *,
    doc_tier: DocTier = "primary",
    superseded_by: str | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=f"Nội dung {chunk_id}",
            title="Tài liệu CTUT",
            effective=True,
            issued_date=date(2025, 4, 3),
            doc_tier=doc_tier,
            superseded_by=superseded_by,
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


def test_rrf_fuse_tier_and_superseded_weights_and_validation() -> None:
    assert DEFAULT_TIER_WEIGHTS == {"primary": 1.0, "handbook": 0.85, "report": 0.35}
    assert DEFAULT_SUPERSEDED_WEIGHT == 0.75

    rankings = [
        [_rc("report:0", doc_tier="report")],
        [_rc("handbook:0", doc_tier="handbook")],
        [_rc("primary:0", doc_tier="primary")],
        [_rc("superseded:0", doc_tier="primary", superseded_by="new-doc")],
        [_rc("blank-sup:0", doc_tier="primary", superseded_by="   ")],
    ]

    weighted = rrf_fuse(
        rankings,
        k=60,
        tier_weights=DEFAULT_TIER_WEIGHTS,
        superseded_weight=DEFAULT_SUPERSEDED_WEIGHT,
    )
    assert [item.chunk.id for item in weighted] == [
        "primary:0",
        "blank-sup:0",
        "handbook:0",
        "superseded:0",
        "report:0",
    ]
    by_id = {item.chunk.id: item.score for item in weighted}
    base = 1.0 / 61.0
    assert by_id["primary:0"] == pytest.approx(base * 1.0)
    assert by_id["blank-sup:0"] == pytest.approx(base * 1.0)
    assert by_id["handbook:0"] == pytest.approx(base * 0.85)
    assert by_id["superseded:0"] == pytest.approx(base * 0.75)
    assert by_id["report:0"] == pytest.approx(base * 0.35)

    # Default (no weights) preserves raw RRF scores exactly.
    raw = rrf_fuse(rankings, k=60)
    assert all(item.score == base for item in raw)

    # Validation for weights and diversity caps (even with empty rankings / top_n=0).
    bad_weights: list[object] = [
        True,
        False,
        "0.5",
        float("nan"),
        float("inf"),
        float("-inf"),
        0.0,
        -0.1,
        1.01,
    ]
    for bad in bad_weights:
        with pytest.raises(ValueError):
            rrf_fuse([], superseded_weight=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            rrf_fuse([], top_n=0, tier_weights={"report": bad})  # type: ignore[dict-item]

    for bad_cap in (0, -1, True, False):
        with pytest.raises(ValueError):
            rrf_fuse([], max_report_chunks=bad_cap)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            rrf_fuse([], max_chunks_per_doc=bad_cap)  # type: ignore[arg-type]


def test_rrf_fuse_diversity_caps_and_overflow_backfill() -> None:
    # 6 report chunks (distinct docs) + 2 primary chunks.
    r_reports = [_rc(f"rep-{i}:0", doc_tier="report") for i in range(6)]
    r_primaries = [_rc(f"pri-{i}:0", doc_tier="primary") for i in range(2)]

    # Weighted: 2 primaries outscore all 6 reports, then 2 reports enter primary selection,
    # and overflow backfills remaining slots with 0 dropped chunks.
    fused_all = rrf_fuse(
        [r_reports, r_primaries],
        k=60,
        top_n=None,
        tier_weights=DEFAULT_TIER_WEIGHTS,
        max_report_chunks=2,
        max_chunks_per_doc=4,
    )
    assert [item.chunk.id for item in fused_all] == [
        "pri-0:0",
        "pri-1:0",
        "rep-0:0",
        "rep-1:0",
        "rep-2:0",
        "rep-3:0",
        "rep-4:0",
        "rep-5:0",
    ]

    # When reports outrank primaries in raw score order, max_report_chunks=2 lets 2 reports
    # through, admits primaries ahead of capped reports, then backfills from overflow in order.
    fused_capped = rrf_fuse(
        [r_reports + r_primaries],
        k=60,
        top_n=6,
        tier_weights=None,
        max_report_chunks=2,
        max_chunks_per_doc=4,
    )
    assert [item.chunk.id for item in fused_capped] == [
        "rep-0:0",
        "rep-1:0",
        "pri-0:0",
        "pri-1:0",
        "rep-2:0",
        "rep-3:0",
    ]

    # max_chunks_per_doc backfills excess chunks from the same doc after other docs.
    same_doc = [_rc(f"doc-a:{i}", doc_tier="primary") for i in range(4)] + [
        _rc("doc-b:0", doc_tier="primary")
    ]
    fused_doc_cap = rrf_fuse([same_doc], k=60, top_n=4, max_chunks_per_doc=2)
    assert [item.chunk.id for item in fused_doc_cap] == [
        "doc-a:0",
        "doc-a:1",
        "doc-b:0",
        "doc-a:2",
    ]


def test_hybrid_retriever_min_pool_k_and_exact_report_cap() -> None:
    class _RecordingDense:
        def __init__(self, hits: list[RetrievedChunk]) -> None:
            self._hits = hits
            self.ks: list[int] = []

        def retrieve(
            self,
            query: str,
            k: int = 30,
            cohort: int | None = None,
        ) -> list[RetrievedChunk]:
            del query, cohort
            self.ks.append(k)
            return list(self._hits[:k])

    class _RecordingBm25:
        def __init__(self, hits: list[RetrievedChunk]) -> None:
            self._hits = hits
            self.ks: list[int] = []

        def search(
            self,
            query: str,
            k: int = 30,
            *,
            only_effective: bool = True,
            cohort: int | None = None,
        ) -> list[RetrievedChunk]:
            del query, only_effective, cohort
            self.ks.append(k)
            return list(self._hits[:k])

    hits = [_rc(f"rep-{i}:0", doc_tier="report") for i in range(4)] + [
        _rc("pri-0:0", doc_tier="primary"),
        _rc("pri-1:0", doc_tier="primary"),
    ]
    dense = _RecordingDense(hits)
    bm25 = _RecordingBm25(hits)

    # Default candidate_multiplier=6, min_pool_k=80, max_chunks_per_doc=6.
    default_hybrid = HybridRetriever(dense=dense, bm25=bm25)  # type: ignore[arg-type]
    assert default_hybrid.max_chunks_per_doc == 6
    default_hybrid.retrieve("học phí", k=5)
    default_hybrid.retrieve("học phí", k=20)
    assert dense.ks == [80, 120]
    assert bm25.ks == [80, 120]

    # HybridRetriever.retrieve() forwards max_chunks_per_doc to rrf_fuse.
    doc_hits = [_rc(f"doc-a:{i}", doc_tier="primary") for i in range(5)] + [
        _rc("doc-b:0", doc_tier="primary")
    ]
    doc_cap_hybrid = HybridRetriever(
        dense=_RecordingDense(doc_hits),  # type: ignore[arg-type]
        bm25=_RecordingBm25(doc_hits),  # type: ignore[arg-type]
        tier_weights=None,
        max_chunks_per_doc=2,
    )
    doc_cap_res = doc_cap_hybrid.retrieve("học phí", k=3)
    assert [item.chunk.id for item in doc_cap_res] == ["doc-a:0", "doc-a:1", "doc-b:0"]

    # min_pool_k=0 disables floor -> pool_k = max(k * candidate_multiplier, k).
    no_floor = HybridRetriever(dense=dense, bm25=bm25, min_pool_k=0)  # type: ignore[arg-type]
    no_floor.retrieve("học phí", k=5)
    assert dense.ks[-1] == 30
    assert bm25.ks[-1] == 30

    # Explicit max_report_chunks=3 at k=5 must NOT be silently clamped down to k // 4 == 1.
    exact_cap = HybridRetriever(
        dense=dense,
        bm25=bm25,  # type: ignore[arg-type]
        tier_weights=None,
        max_report_chunks=3,
    )
    results = exact_cap.retrieve("báo cáo", k=5)
    assert [item.chunk.id for item in results] == [
        "rep-0:0",
        "rep-1:0",
        "rep-2:0",
        "pri-0:0",
        "pri-1:0",
    ]

    # Caller mutation of tier_weights dict after init must not affect retriever state.
    custom_weights = {"primary": 1.0, "handbook": 0.85, "report": 0.35}
    isolated = HybridRetriever(
        dense=dense,
        bm25=bm25,  # type: ignore[arg-type]
        tier_weights=custom_weights,
        max_report_chunks=4,
    )
    custom_weights["report"] = 1.0
    isolated_res = isolated.retrieve("học phí", k=2)
    assert [item.chunk.id for item in isolated_res] == ["pri-0:0", "pri-1:0"]

    # Rejects negative / bool min_pool_k and invalid weights/caps.
    for bad_pool in (-1, True, False):
        with pytest.raises(ValueError):
            HybridRetriever(dense=dense, bm25=bm25, min_pool_k=bad_pool)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HybridRetriever(dense=dense, bm25=bm25, superseded_weight=0.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HybridRetriever(dense=dense, bm25=bm25, tier_weights={"report": 1.5})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HybridRetriever(dense=dense, bm25=bm25, max_report_chunks=0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HybridRetriever(dense=dense, bm25=bm25, max_chunks_per_doc=True)  # type: ignore[arg-type]


def _rc_titled(
    chunk_id: str,
    title: str,
    score: float = 0.5,
    *,
    doc_tier: DocTier = "primary",
    superseded_by: str | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=f"Nội dung {chunk_id}",
            title=title,
            effective=True,
            issued_date=date(2025, 4, 3),
            doc_tier=doc_tier,
            superseded_by=superseded_by,
        ),
        score=score,
    )


def test_rrf_fuse_year_multipliers_and_max_rrf_bound() -> None:
    assert DEFAULT_YEAR_MISMATCH_WEIGHT == 0.75

    qd731 = _rc_titled(
        "qd731:0",
        "Quyết định 731/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 CTUT",
        superseded_by="qd425",
    )
    qd425 = _rc_titled(
        "qd425:0",
        "Quyết định 425/QĐ-ĐHKTCN về mức thu học phí năm học 2026–2027 CTUT",
    )
    timeless = _rc_titled(
        "qc336:0",
        "Quy chế đào tạo trình độ đại học 03/04/2025",
    )

    fused_2526 = rrf_fuse(
        [[qd425, qd731, timeless], [qd425, qd731, timeless]],
        k=60,
        tier_weights=DEFAULT_TIER_WEIGHTS,
        superseded_weight=DEFAULT_SUPERSEDED_WEIGHT,
        query_years=frozenset({(2025, 2026)}),
        year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT,
    )
    by_id = {item.chunk.id: item.score for item in fused_2526}
    assert by_id["qd731:0"] == pytest.approx(2.0 / 62.0)  # waived superseded
    assert by_id["qd425:0"] == pytest.approx((2.0 / 61.0) * 0.75)  # conflicting year
    assert by_id["qc336:0"] == pytest.approx(2.0 / 63.0)  # timeless unchanged
    assert max(by_id.values()) <= (2.0 / 61.0) + 1e-12
    assert [item.chunk.id for item in fused_2526] == ["qd731:0", "qc336:0", "qd425:0"]

    # Query without academic year -> unchanged superseded penalty
    fused_general = rrf_fuse(
        [[qd425, qd731]],
        k=60,
        tier_weights=DEFAULT_TIER_WEIGHTS,
        superseded_weight=DEFAULT_SUPERSEDED_WEIGHT,
        query_years=frozenset(),
        year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT,
    )
    assert [item.chunk.id for item in fused_general] == ["qd425:0", "qd731:0"]
    assert fused_general[1].score == pytest.approx((1.0 / 62.0) * 0.75)

    for bad_w in (0.0, -0.1, 1.01, True, False, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            rrf_fuse([], year_mismatch_weight=bad_w)  # type: ignore[arg-type]


def test_hybrid_retriever_year_boost_defaults_single_flag_and_validation() -> None:
    class _StaticDense:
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

    class _StaticBm25:
        def __init__(self, items: list[RetrievedChunk]) -> None:
            self._items = items

        def search(
            self,
            query: str,
            k: int = 30,
            only_effective: bool = True,
            cohort: int | None = None,
        ) -> list[RetrievedChunk]:
            del query, only_effective, cohort
            return list(self._items[:k])

    qd425 = _rc_titled(
        "qd425:0",
        "Quyết định 425 mức thu học phí năm học 2026–2027",
    )
    qd731 = _rc_titled(
        "qd731:0",
        "Quyết định 731 mức thu học phí năm học 2025–2026",
        superseded_by="qd425",
    )
    hits = [qd425, qd731]

    # Default off preserves existing behavior completely
    default_h = HybridRetriever(
        dense=_StaticDense(hits),  # type: ignore[arg-type]
        bm25=_StaticBm25(hits),  # type: ignore[arg-type]
    )
    assert default_h.enable_year_boost is False
    assert default_h.year_mismatch_weight == DEFAULT_YEAR_MISMATCH_WEIGHT
    res_off = default_h.retrieve("Mức thu học phí năm học 2025–2026", k=2)
    assert [r.chunk.id for r in res_off] == ["qd425:0", "qd731:0"]

    # Single-flag activation: enable_year_boost=True alone activates waiver AND 0.75 penalty
    year_h = HybridRetriever(
        dense=_StaticDense(hits),  # type: ignore[arg-type]
        bm25=_StaticBm25(hits),  # type: ignore[arg-type]
        enable_year_boost=True,
    )
    res_on = year_h.retrieve("Mức thu học phí năm học 2025–2026", k=2)
    assert [r.chunk.id for r in res_on] == ["qd731:0", "qd425:0"]
    assert res_on[0].score == pytest.approx(2.0 / 62.0)
    assert res_on[1].score == pytest.approx((2.0 / 61.0) * DEFAULT_YEAR_MISMATCH_WEIGHT)

    # No academic year in query -> 100% no-op even when enabled
    res_no_year = year_h.retrieve("Học phí hiện nay là bao nhiêu?", k=2)
    assert [r.chunk.id for r in res_no_year] == ["qd425:0", "qd731:0"]

    for bad_flag in (1, 0, "true", None):
        with pytest.raises(ValueError):
            HybridRetriever(
                dense=_StaticDense(hits),  # type: ignore[arg-type]
                bm25=_StaticBm25(hits),  # type: ignore[arg-type]
                enable_year_boost=bad_flag,  # type: ignore[arg-type]
            )
    for bad_w in (0.0, -0.5, 1.5, True, float("nan")):
        with pytest.raises(ValueError):
            HybridRetriever(
                dense=_StaticDense(hits),  # type: ignore[arg-type]
                bm25=_StaticBm25(hits),  # type: ignore[arg-type]
                year_mismatch_weight=bad_w,  # type: ignore[arg-type]
            )
