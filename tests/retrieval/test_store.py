from datetime import date
from pathlib import Path

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore


def _chunk(
    chunk_id: str,
    doc_id: str,
    *,
    effective: bool = True,
    cohort_from: int | None = None,
    cohort_to: int | None = None,
) -> Chunk:
    return Chunk(
        id=chunk_id,
        doc_id=doc_id,
        text=f"Nội dung {chunk_id}",
        title=f"Tiêu đề {doc_id}",
        article="Điều 1",
        page=1,
        effective=effective,
        issued_date=date(2025, 4, 3),
        source_url=f"https://ctuet.edu.vn/{doc_id}.pdf",
        cohort_from=cohort_from,
        cohort_to=cohort_to,
    )


def test_upsert_then_search_returns_nearest() -> None:
    chunks = [_chunk("d1:0", "d1"), _chunk("d2:0", "d2"), _chunk("d3:0", "d3")]
    vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]

    with VectorStore(":memory:") as store:
        store.upsert(chunks, vectors)
        hits = store.search([0.1, 0.99, 0.0], k=2)

    assert len(hits) == 2
    assert isinstance(hits[0], RetrievedChunk)
    assert hits[0].chunk.id == "d2:0"
    assert hits[0].score > hits[1].score


def test_only_effective_filters_out_expired_docs() -> None:
    chunks = [
        _chunk("eff:0", "doc-eff", effective=True),
        _chunk("exp:0", "doc-exp", effective=False),
    ]
    vectors = [[0.7, 0.7], [1.0, 0.0]]

    with VectorStore(":memory:") as store:
        store.upsert(chunks, vectors)
        eff_only = store.search([1.0, 0.0], k=5, only_effective=True)
        all_docs = store.search([1.0, 0.0], k=5, only_effective=False)

    assert [h.chunk.doc_id for h in eff_only] == ["doc-eff"]
    assert {h.chunk.doc_id for h in all_docs} == {"doc-eff", "doc-exp"}


def test_cohort_filter_excludes_non_applicable_docs() -> None:
    chunks = [
        _chunk("all:0", "all-cohorts", cohort_from=None, cohort_to=None),
        _chunk("k25:0", "from-2025", cohort_from=2025, cohort_to=None),
        _chunk("k21:0", "2021-2024", cohort_from=2021, cohort_to=2024),
        _chunk("old:0", "to-2023", cohort_from=None, cohort_to=2023),
    ]
    vectors = [[1.0, 0.0], [0.95, 0.05], [0.9, 0.1], [0.85, 0.15]]

    with VectorStore(":memory:") as store:
        store.upsert(chunks, vectors)
        hits_2025 = store.search([1.0, 0.0], k=10, cohort=2025)
        hits_2023 = store.search([1.0, 0.0], k=10, cohort=2023)
        hits_none = store.search([1.0, 0.0], k=10, cohort=None)

    assert {h.chunk.doc_id for h in hits_2025} == {"all-cohorts", "from-2025"}
    assert {h.chunk.doc_id for h in hits_2023} == {"all-cohorts", "2021-2024", "to-2023"}
    assert {h.chunk.doc_id for h in hits_none} == {
        "all-cohorts",
        "from-2025",
        "2021-2024",
        "to-2023",
    }


def test_upsert_is_idempotent() -> None:
    chunks = [_chunk("d1:0", "d1"), _chunk("d2:0", "d2")]
    vectors = [[1.0, 0.0], [0.0, 1.0]]

    with VectorStore(":memory:") as store:
        store.upsert(chunks, vectors)
        store.upsert(chunks, vectors)
        assert store.count() == 2


def test_reset_removes_stale_chunks() -> None:
    with VectorStore(":memory:") as store:
        store.upsert(
            [_chunk("old:0", "old"), _chunk("old:1", "old"), _chunk("old:2", "old")],
            [[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]],
        )
        assert store.count() == 3

        store.reset()
        assert store.count() == 0

        store.upsert([_chunk("new:0", "new"), _chunk("new:1", "new")], [[1.0, 0.0], [0.0, 1.0]])
        assert store.count() == 2
        hits = store.search([1.0, 0.0], k=5)
        assert all(h.chunk.doc_id == "new" for h in hits)


def test_vector_store_local_path_persists_across_reopen(tmp_path: Path) -> None:
    db_path = str(tmp_path / "qdrant")
    chunks = [_chunk("p1:0", "persist-doc")]
    vectors = [[1.0, 0.0, 0.0]]

    with VectorStore(db_path) as s1:
        s1.upsert(chunks, vectors)
        assert s1.count() == 1

    with VectorStore(db_path) as s2:
        assert s2.count() == 1
        hits = s2.search([1.0, 0.0, 0.0], k=1)
        assert hits[0].chunk == chunks[0]
