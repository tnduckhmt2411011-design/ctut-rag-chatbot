import json
import sys
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.index_io import load_chunks, restore_index, write_chunks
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
