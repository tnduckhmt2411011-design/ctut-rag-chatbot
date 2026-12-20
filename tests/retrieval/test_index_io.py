import json
import sys
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.index_io import (
    load_chunks,
    load_index_meta,
    restore_index,
    write_chunks,
    write_index_meta,
)
from ctut_rag.retrieval.store import VectorStore

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _sample_chunks() -> list[Chunk]:
    return [
        Chunk(
            id="qc-2025:0",
            doc_id="qc-2025",
            text="Quy chế đào tạo 2025 > Điều 1\nÁp dụng cho sinh viên CTUT.",
            title="Quy chế đào tạo 2025",
            article="Điều 1",
            page=2,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url="https://ctuet.edu.vn/qc2025.pdf",
            cohort_from=2025,
            cohort_to=None,
        ),
        Chunk(
            id="tt-email:0",
            doc_id="tt-email",
            text="Hướng dẫn Email SV\nLiên hệ trungtamcds@ctuet.edu.vn.",
            title="Hướng dẫn Email SV",
            article=None,
            page=None,
            effective=True,
            issued_date=None,
            source_url="https://ctuet.edu.vn/email",
            cohort_from=None,
            cohort_to=None,
        ),
    ]


def test_write_then_load_chunks_roundtrip(tmp_path: Path) -> None:
    chunks = _sample_chunks()
    index_dir = tmp_path / "idx"

    write_chunks(chunks, index_dir)
    loaded = load_chunks(index_dir)

    assert loaded == chunks


def test_restore_index_populates_empty_store_without_embedding_documents(tmp_path: Path) -> None:
    chunks = _sample_chunks()
    index_dir = tmp_path / "index"
    cache_dir = index_dir / "embed_cache"

    # Warm disk cache cleanly first.
    with Embedder(
        "BAAI/bge-m3",
        cache_dir=cache_dir,
        encode_fn=lambda texts: [[float(i + 1), 1.0, 0.5] for i, _ in enumerate(texts)],
    ) as warm_emb:
        warm_emb.embed([c.text for c in chunks])
    write_chunks(chunks, index_dir)

    # Restore into an empty store using a counting/failing encoder -> 0 encode calls allowed.
    recompute_calls = 0

    def _forbidden_encode(texts: list[str]) -> list[list[float]]:
        nonlocal recompute_calls
        recompute_calls += 1
        raise AssertionError("restore_index must not re-encode cached chunks")

    with (
        VectorStore(":memory:") as store,
        Embedder("BAAI/bge-m3", cache_dir=cache_dir, encode_fn=_forbidden_encode) as cold_emb,
    ):
        restored = restore_index(store, index_dir, cold_emb)
        assert restored == len(chunks)
        assert store.count() == len(chunks)
        assert recompute_calls == 0

        # Calling restore_index again when populated is a fast no-op.
        assert restore_index(store, index_dir, cold_emb) == len(chunks)


def test_build_index_cli_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import build_index

    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "\n".join(
            [
                "doc_id,title,doc_type,source_url,issued_date,effective,path,cohort_from,cohort_to",
                "doc-1,Quy chế 1,quy_che_dao_tao,https://ctuet.edu.vn/1,2025-04-03,true,data/raw/1.pdf,2025,",
                "doc-2,Thông báo 2,hoc_phi,https://ctuet.edu.vn/2,2024-09-01,false,data/raw/2.html,,",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    proc_dir = tmp_path / "processed"
    proc_dir.mkdir()
    (proc_dir / "doc-1.jsonl").write_text(
        json.dumps(
            {
                "doc_id": "doc-1",
                "page": 1,
                "text": "Điều 1. Quy định chung\nÁp dụng K2025.",
                "ocr_used": False,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (proc_dir / "doc-2.jsonl").write_text(
        json.dumps(
            {"doc_id": "doc-2", "page": None, "text": "Thông báo cũ.", "ocr_used": False},
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        build_index,
        "_make_embedder",
        lambda model_name, cache_dir, **_kw: Embedder(
            model_name,
            cache_dir=cache_dir,
            encode_fn=lambda texts: [[1.0, float(i + 1), 0.2] for i, _ in enumerate(texts)],
        ),
    )

    index_dir = tmp_path / "index"
    qdrant_path = index_dir / "qdrant"
    rc = build_index.main(
        [
            "--manifest",
            str(manifest),
            "--processed-dir",
            str(proc_dir),
            "--index-dir",
            str(index_dir),
            "--qdrant-url",
            str(qdrant_path),
            "--model",
            "BAAI/bge-m3",
        ]
    )

    assert rc == 0
    loaded = load_chunks(index_dir)
    assert len(loaded) == 2
    with VectorStore(str(qdrant_path)) as store:
        assert store.count() == 2


def test_chunks_effective_false_and_index_meta_roundtrip(tmp_path: Path) -> None:
    ineff = Chunk(
        id="old:0",
        doc_id="old",
        text="Văn bản hết hiệu lực",
        title="Quy chế cũ",
        article=None,
        page=1,
        effective=False,
        issued_date=None,
        source_url="https://ctuet.edu.vn/old.pdf",
        cohort_from=2021,
        cohort_to=2024,
    )
    write_chunks([ineff], tmp_path)
    assert load_chunks(tmp_path) == [ineff]

    assert load_index_meta(tmp_path) is None
    meta = {"embed_model": "intfloat/multilingual-e5-small", "dim": 384, "chunk_count": 1}
    write_index_meta(meta, tmp_path)
    assert load_index_meta(tmp_path) == meta

    (tmp_path / "index_meta.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="index_meta.json"):
        load_index_meta(tmp_path)


def test_load_chunks_reports_filename_and_line_on_invalid_records(tmp_path: Path) -> None:
    chunks = _sample_chunks()
    write_chunks(chunks, tmp_path)
    chunks_path = tmp_path / "chunks.jsonl"
    lines = chunks_path.read_text(encoding="utf-8").splitlines()

    chunks_path.write_text(lines[0] + "\n{not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"chunks\.jsonl:2"):
        load_chunks(tmp_path)

    bad_eff = json.loads(lines[1])
    bad_eff["effective"] = "false"
    chunks_path.write_text(
        lines[0] + "\n" + json.dumps(bad_eff, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"chunks\.jsonl:2.*bool"):
        load_chunks(tmp_path)


def test_restore_index_checks_model_mismatch_and_heals_partial_store(tmp_path: Path) -> None:
    chunks = _sample_chunks()
    index_dir = tmp_path / "idx"
    write_chunks(chunks, index_dir)
    write_index_meta({"embed_model": "model-a", "dim": 2}, index_dir)

    with (
        Embedder("model-b", encode_fn=lambda ts: [[1.0, 0.0] for _ in ts]) as wrong_emb,
        VectorStore(":memory:") as store,
    ):
        with pytest.raises(ValueError, match="mismatch"):
            restore_index(store, index_dir, wrong_emb)

    with (
        Embedder(
            "model-a",
            cache_dir=index_dir / "embed_cache",
            encode_fn=lambda ts: [[1.0, float(i + 1)] for i, _ in enumerate(ts)],
        ) as right_emb,
        VectorStore(":memory:") as store,
    ):
        # Simulate partial state: only 1 of 2 chunks present
        store.upsert([chunks[0]], [[1.0, 0.0]])
        assert store.count() == 1

        restored = restore_index(store, index_dir, right_emb)
        assert restored == 2
        assert store.count() == 2
        hits = store.search([1.0, 1.0], k=5, only_effective=False)
        assert {h.chunk.id for h in hits} == {c.id for c in chunks}


def test_build_index_cli_derives_qdrant_path_and_refuses_empty_corpus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import build_index

    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "doc_id,title,doc_type,effective,issued_date,source_url,path,"
        "cohort_from,cohort_to\n"
        "doc-1,Quy che,quy_che_dao_tao,true,2025-04-03,https://ctuet.edu.vn/d1.pdf,"
        "data/raw/d1.pdf,2025,\n",
        encoding="utf-8",
    )
    proc_dir = tmp_path / "processed"
    proc_dir.mkdir()
    (proc_dir / "doc-1.jsonl").write_text(
        json.dumps({"doc_id": "doc-1", "page": 1, "text": "Điều 1. Nội dung", "ocr_used": False})
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        build_index,
        "_make_embedder",
        lambda model_name, cache_dir, **_kw: Embedder(
            model_name,
            cache_dir=cache_dir,
            encode_fn=lambda texts: [[1.0, 0.5] for _ in texts],
        ),
    )
    unused_default = tmp_path / "default_qdrant"
    monkeypatch.setenv("QDRANT_URL", str(unused_default))

    custom_idx = tmp_path / "custom_index"
    rc = build_index.main(
        [
            "--manifest",
            str(manifest),
            "--processed-dir",
            str(proc_dir),
            "--index-dir",
            str(custom_idx),
            "--model",
            "BAAI/bge-m3",
        ]
    )
    assert rc == 0
    assert not unused_default.exists()
    assert (custom_idx / "qdrant").exists()
    meta = load_index_meta(custom_idx)
    assert meta is not None and meta["embed_model"] == "BAAI/bge-m3" and meta["dim"] == 2

    # Empty corpus (whitespace-only processed JSONL) must exit 1 and keep existing store intact
    (proc_dir / "doc-1.jsonl").write_text(
        json.dumps({"doc_id": "doc-1", "page": 1, "text": "   ", "ocr_used": False}) + "\n",
        encoding="utf-8",
    )
    rc_empty = build_index.main(
        [
            "--manifest",
            str(manifest),
            "--processed-dir",
            str(proc_dir),
            "--index-dir",
            str(custom_idx),
            "--model",
            "BAAI/bge-m3",
        ]
    )
    assert rc_empty == 1
    with VectorStore(str(custom_idx / "qdrant")) as store:
        assert store.count() == 1


def test_record_to_chunk_legacy_fallback_and_roundtrip() -> None:
    from ctut_rag.retrieval._serde import chunk_to_record, record_to_chunk

    legacy_record = {
        "id": "qc-so-tay-sinh-vien-2023:0",
        "doc_id": "qc-so-tay-sinh-vien-2023",
        "text": "Nội dung sổ tay",
        "title": "Sổ tay sinh viên 2023",
        "article": None,
        "page": 1,
        "effective": True,
        "issued_date": "2023-04-26",
        "source_url": "https://ctuet.edu.vn/st2023.pdf",
        "cohort_from": None,
        "cohort_to": None,
    }
    legacy_chunk = record_to_chunk(legacy_record)
    assert legacy_chunk.doc_tier == "handbook"
    assert legacy_chunk.doc_type is None
    assert legacy_chunk.superseded_by is None

    with pytest.raises(ValueError, match="doc_tier"):
        record_to_chunk({**legacy_record, "doc_tier": "blog"})
    with pytest.raises(ValueError, match="doc_tier"):
        record_to_chunk({**legacy_record, "doc_tier": 123})

    full_chunk = Chunk(
        id="hp-old:0",
        doc_id="hp-old",
        text="Biểu phí cũ",
        title="Quy định học phí 2024",
        article="Điều 1",
        page=1,
        effective=False,
        issued_date=date(2024, 1, 1),
        source_url="https://ctuet.edu.vn/hp-old.pdf",
        cohort_from=2024,
        cohort_to=2025,
        doc_type="hoc_phi",
        doc_tier="report",
        superseded_by="hp-new",
    )
    record = chunk_to_record(full_chunk)
    assert record["doc_type"] == "hoc_phi"
    assert record["doc_tier"] == "report"
    assert record["superseded_by"] == "hp-new"
    assert record_to_chunk(record) == full_chunk


def test_restore_index_reupserts_on_metadata_only_change_without_reencoding(
    tmp_path: Path,
) -> None:
    import dataclasses

    from qdrant_client import models

    from ctut_rag.retrieval.index_io import (
        QDRANT_SYNC_FILENAME,
        compute_file_sha256,
        write_qdrant_sync,
    )

    chunks = _sample_chunks()
    index_dir = tmp_path / "index"
    qdrant_path = index_dir / "qdrant"
    cache_dir = index_dir / "embed_cache"

    with Embedder(
        "BAAI/bge-m3",
        cache_dir=cache_dir,
        encode_fn=lambda texts: [[float(i + 1), 1.0, 0.5] for i, _ in enumerate(texts)],
    ) as warm_emb:
        vectors = warm_emb.embed([c.text for c in chunks])

    write_chunks(chunks, index_dir)
    old_sha = compute_file_sha256(index_dir / "chunks.jsonl")
    write_qdrant_sync(index_dir, old_sha)
    with VectorStore(str(qdrant_path)) as store:
        store.upsert(chunks, vectors)

    mutated = [dataclasses.replace(chunks[0], superseded_by="new-doc"), chunks[1]]
    write_chunks(mutated, index_dir)
    new_sha = compute_file_sha256(index_dir / "chunks.jsonl")
    assert new_sha != old_sha

    encode_calls = 0

    def _forbid_encode(texts: list[str]) -> list[list[float]]:
        nonlocal encode_calls
        encode_calls += 1
        raise AssertionError("restore_index must not re-encode on metadata-only change")

    with (
        VectorStore(str(qdrant_path)) as store,
        Embedder("BAAI/bge-m3", cache_dir=cache_dir, encode_fn=_forbid_encode) as emb,
    ):
        restored = restore_index(store, index_dir, emb)
        assert restored == len(mutated)
        assert encode_calls == 0
        hits = store.search([1.0, 1.0, 0.5], k=5, only_effective=False)
        by_id = {h.chunk.id: h.chunk for h in hits}
        assert by_id[chunks[0].id].superseded_by == "new-doc"

    sync_data = json.loads((index_dir / QDRANT_SYNC_FILENAME).read_text(encoding="utf-8"))
    assert sync_data["chunks_sha256"] == new_sha

    # Legacy Qdrant point missing doc_tier key must trigger re-upsert with 0 encode calls.
    legacy_idx = tmp_path / "legacy_index"
    legacy_qdrant = legacy_idx / "qdrant"
    write_chunks(chunks, legacy_idx)
    legacy_sha = compute_file_sha256(legacy_idx / "chunks.jsonl")
    write_qdrant_sync(legacy_idx, legacy_sha)
    with VectorStore(str(legacy_qdrant)) as store:
        store._client.create_collection(
            collection_name=store.collection_name,
            vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE),
        )
        store._client.upsert(
            collection_name=store.collection_name,
            points=[
                models.PointStruct(
                    id=idx + 1,
                    vector=vec,
                    payload={
                        "id": chunk.id,
                        "doc_id": chunk.doc_id,
                        "text": chunk.text,
                        "title": chunk.title,
                        "effective": chunk.effective,
                    },
                )
                for idx, (chunk, vec) in enumerate(zip(chunks, vectors, strict=True))
            ],
        )

    with (
        VectorStore(str(legacy_qdrant)) as store,
        Embedder("BAAI/bge-m3", cache_dir=cache_dir, encode_fn=_forbid_encode) as emb,
    ):
        restored = restore_index(store, legacy_idx, emb)
        assert restored == len(chunks)
        assert encode_calls == 0
        sample = store.sample_payload()
        assert sample is not None
        assert {"doc_type", "doc_tier", "superseded_by"}.issubset(sample)
