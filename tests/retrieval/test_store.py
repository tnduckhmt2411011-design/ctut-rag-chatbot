import dataclasses
from datetime import date
from pathlib import Path

import pytest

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
    updated = [dataclasses.replace(chunks[0], text="Nội dung d1 đã cập nhật"), chunks[1]]

    with VectorStore(":memory:") as store:
        store.upsert(chunks, vectors)
        store.upsert(updated, vectors)
        assert store.count() == 2
        hits = store.search([1.0, 0.0], k=1)
        assert hits[0].chunk.text == "Nội dung d1 đã cập nhật"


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


def test_store_rejects_blank_identifiers_and_invalid_vectors() -> None:
    with pytest.raises(ValueError, match="url_or_path"):
        VectorStore("   ")
    with pytest.raises(ValueError, match="collection_name"):
        VectorStore(":memory:", collection_name="  ")

    with VectorStore(":memory:") as store:
        for bad in (float("inf"), float("-inf"), float("nan")):
            with pytest.raises(ValueError, match="finite"):
                store.upsert([_chunk("bad:0", "bad")], [[bad, 1.0]])
        assert store.count() == 0
        assert store.vector_dim() is None

        store.upsert([_chunk("ok:0", "ok")], [[1.0, 0.0]])
        with pytest.raises(ValueError, match="non-empty"):
            store.search([])
        for bad in (float("inf"), float("-inf")):
            with pytest.raises(ValueError, match="finite"):
                store.search([bad, 0.0])


def test_store_uppercase_http_url_does_not_create_local_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _DummyClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            captured.append((args, kwargs))

        def close(self) -> None:
            pass

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("ctut_rag.retrieval.store.QdrantClient", _DummyClient)
    with VectorStore("HTTP://127.0.0.1:6333"):
        pass

    assert captured == [((), {"url": "HTTP://127.0.0.1:6333"})]
    assert not (tmp_path / "HTTP:").exists()


def test_store_rejects_dimension_mismatch_on_upsert_and_search() -> None:
    with VectorStore(":memory:") as store:
        store.upsert([_chunk("c2d:0", "c2d")], [[1.0, 0.0]])
        assert store.vector_dim() == 2
        with pytest.raises(ValueError, match="dimension 2, got 3"):
            store.upsert([_chunk("c3d:0", "c3d")], [[1.0, 0.0, 0.0]])
        with pytest.raises(ValueError, match="dimension 2, got 3"):
            store.search([1.0, 0.0, 0.0], k=3)


def test_store_exact_cohort_boundaries_and_effective_combination() -> None:
    bounded = _chunk("b:0", "bounded-eff", effective=True, cohort_from=2023, cohort_to=2025)
    bounded_ineff = _chunk(
        "bi:0", "bounded-ineff", effective=False, cohort_from=2023, cohort_to=2025
    )
    unbounded = _chunk("u:0", "all-eff", effective=True, cohort_from=None, cohort_to=None)

    with VectorStore(":memory:") as store:
        store.upsert(
            [bounded, bounded_ineff, unbounded],
            [[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]],
        )
        assert {h.chunk.doc_id for h in store.search([1.0, 0.0], cohort=2022)} == {"all-eff"}
        assert {h.chunk.doc_id for h in store.search([1.0, 0.0], cohort=2023)} == {
            "bounded-eff",
            "all-eff",
        }
        assert {h.chunk.doc_id for h in store.search([1.0, 0.0], cohort=2025)} == {
            "bounded-eff",
            "all-eff",
        }
        assert {h.chunk.doc_id for h in store.search([1.0, 0.0], cohort=2026)} == {"all-eff"}
        assert {
            h.chunk.doc_id
            for h in store.search([1.0, 0.0], only_effective=False, cohort=2024)
        } == {"bounded-eff", "bounded-ineff", "all-eff"}


def test_vector_store_sample_payload() -> None:
    with VectorStore(":memory:") as store:
        assert store.sample_payload() is None

        chunk = _chunk("s1:0", "s1")
        store.upsert([chunk], [[1.0, 0.0]])
        sample = store.sample_payload()

    assert isinstance(sample, dict)
    assert "doc_type" in sample
    assert "doc_tier" in sample
    assert "superseded_by" in sample
    assert sample["doc_tier"] == "primary"
    assert sample["superseded_by"] is None
