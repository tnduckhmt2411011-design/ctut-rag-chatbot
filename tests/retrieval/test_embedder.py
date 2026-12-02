import math
import sqlite3
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ctut_rag.retrieval.embedder import Embedder


def test_embed_uses_cache_for_repeated_text(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def _counting_encode(texts: list[str]) -> list[list[float]]:
        calls.append(list(texts))
        return [[float(len(t)), 2.0, 1.0, 0.5] for t in texts]

    cache_dir = tmp_path / "embed_cache"
    with Embedder("BAAI/bge-m3", cache_dir=cache_dir, encode_fn=_counting_encode) as emb1:
        vecs1 = emb1.embed(["Quy chế đào tạo", "Học bổng", "Quy chế đào tạo"])

    assert len(calls) == 1
    assert sorted(calls[0]) == ["Học bổng", "Quy chế đào tạo"]
    assert len(vecs1) == 3
    assert vecs1[0] == pytest.approx(vecs1[2])
    for vec in vecs1:
        norm = math.sqrt(sum(x * x for x in vec))
        assert math.isclose(norm, 1.0, rel_tol=1e-5)

    second_calls: list[list[str]] = []

    def _fail_if_called(texts: list[str]) -> list[list[float]]:
        second_calls.append(list(texts))
        raise AssertionError("Expected disk cache hit without calling encode_fn")

    with Embedder("BAAI/bge-m3", cache_dir=cache_dir, encode_fn=_fail_if_called) as emb2:
        vecs2 = emb2.embed(["Học bổng", "Quy chế đào tạo"])

    assert second_calls == []
    assert emb2.cache_hits == 2
    assert emb2.cache_misses == 0
    assert vecs2[0] == pytest.approx(vecs1[1])
    assert vecs2[1] == pytest.approx(vecs1[0])


def test_embedder_e5_prefixes_query_and_passage_separately(tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def _encode(texts: list[str]) -> list[list[float]]:
        seen.append(list(texts))
        return [[1.0, 0.0] if t.startswith("query:") else [0.0, 1.0] for t in texts]

    with Embedder(
        "intfloat/multilingual-e5-large",
        cache_dir=tmp_path / "e5",
        encode_fn=_encode,
    ) as e5:
        p_vec = e5.embed(["abc"])[0]
        q_vec_1 = e5.embed_query("abc")
        q_vec_2 = e5.embed_query("abc")

    assert seen == [["passage: abc"], ["query: abc"], ["query: abc"]]
    assert p_vec == pytest.approx([0.0, 1.0])
    assert q_vec_1 == pytest.approx([1.0, 0.0])
    assert q_vec_2 == pytest.approx([1.0, 0.0])
    assert e5.cache_hits == 0

    with sqlite3.connect(tmp_path / "e5" / "embeddings.sqlite3") as conn:
        row_count = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    assert row_count == 1

    bge_seen: list[list[str]] = []
    with Embedder(
        "BAAI/bge-m3",
        cache_dir=tmp_path / "bge",
        encode_fn=lambda ts: bge_seen.append(list(ts)) or [[1.0, 0.0] for _ in ts],
    ) as bge:
        bge.embed(["abc"])
        bge.embed_query("abc")
    assert bge_seen == [["abc"], ["abc"]]


def test_embedder_empty_list_and_invalid_vector_validation(tmp_path: Path) -> None:
    calls = 0

    def _nan_encode(texts: list[str]) -> list[list[float]]:
        nonlocal calls
        calls += 1
        return [[float("nan"), 1.0] for _ in texts]

    with Embedder("BAAI/bge-m3", cache_dir=tmp_path / "err", encode_fn=_nan_encode) as emb:
        assert emb.embed([]) == []
        assert calls == 0
        with pytest.raises(ValueError, match="finite"):
            emb.embed(["bad vector"])


def test_embed_ignores_non_e5_substring_and_reports_progress(tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def _encode(texts: list[str]) -> list[list[float]]:
        seen.append(list(texts))
        return [[1.0, float(len(t))] for t in texts]

    updates: list[tuple[int, int]] = []
    with Embedder(
        "org/de5ign-v1",
        cache_dir=tmp_path / "prog",
        batch_size=2,
        encode_fn=_encode,
    ) as emb:
        emb.embed(
            ["a", "bb", "ccc", "dddd", "eeeee"],
            on_progress=lambda done, total: updates.append((done, total)),
        )
        emb.embed_query("check")

    # "de5ign" must NOT receive E5 passage:/query: prefixes.
    assert [t for batch in seen for t in batch] == ["a", "bb", "ccc", "dddd", "eeeee", "check"]
    assert updates == [(2, 5), (4, 5), (5, 5)]

    with pytest.raises(ValueError, match="max_seq_length"):
        Embedder("BAAI/bge-m3", max_seq_length=0)
    with pytest.raises(ValueError, match="torch_threads"):
        Embedder("BAAI/bge-m3", torch_threads=0)


def test_embedder_concurrent_threadpool_and_empty_mem_cache(tmp_path: Path) -> None:
    def _encode(texts: list[str]) -> list[list[float]]:
        return [[float(len(t) + 1), 1.0] for t in texts]

    with Embedder(
        "intfloat/multilingual-e5-small",
        cache_dir=tmp_path / "threads",
        encode_fn=_encode,
    ) as emb:
        def _worker(idx: int) -> tuple[list[float], list[float]]:
            p = emb.embed([f"điều {idx % 3}"])[0]
            q = emb.embed_query(f"câu hỏi {idx}")
            return p, q

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_worker, range(12)))

        assert len(results) == 12
        assert emb._mem_cache == {}
        assert 3 <= emb.cache_misses <= 12
        assert emb.cache_hits + emb.cache_misses == 12

        hits_before = emb.cache_hits
        misses_before = emb.cache_misses
        _ = emb.embed(["điều 0", "điều 1", "điều 2"])
        assert emb.cache_hits == hits_before + 3
        assert emb.cache_misses == misses_before

    with sqlite3.connect(tmp_path / "threads" / "embeddings.sqlite3") as conn:
        assert conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0] == 3


def test_embedder_rejects_zero_norm_and_closed_operations(tmp_path: Path) -> None:
    with Embedder(
        "BAAI/bge-m3",
        encode_fn=lambda ts: [[0.0, 0.0] for _ in ts],
    ) as emb:
        with pytest.raises(ValueError, match="non-zero"):
            emb.embed(["zero"])

    emb2 = Embedder(
        "BAAI/bge-m3",
        cache_dir=tmp_path / "closed",
        encode_fn=lambda ts: [[1.0, 0.0] for _ in ts],
    )
    emb2.close()
    with pytest.raises(RuntimeError, match="closed"):
        emb2.embed(["abc"])
    with pytest.raises(RuntimeError, match="closed"):
        emb2.embed_query("abc")
    with pytest.raises(RuntimeError, match="closed"):
        emb2.count_tokens("abc")


def test_embedder_max_seq_length_isolates_cache_keys(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    cache_dir = tmp_path / "seq_cache"

    with Embedder(
        "BAAI/bge-m3",
        cache_dir=cache_dir,
        max_seq_length=128,
        encode_fn=lambda ts: calls.append(list(ts)) or [[1.0, 0.0] for _ in ts],
    ) as e128:
        e128.embed(["same text"])

    with Embedder(
        "BAAI/bge-m3",
        cache_dir=cache_dir,
        max_seq_length=512,
        encode_fn=lambda ts: calls.append(list(ts)) or [[0.0, 1.0] for _ in ts],
    ) as e512:
        v512 = e512.embed(["same text"])[0]
        assert e512.cache_hits == 0

    assert calls == [["same text"], ["same text"]]
    assert v512 == pytest.approx([0.0, 1.0])
    with sqlite3.connect(cache_dir / "embeddings.sqlite3") as conn:
        assert conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0] == 2


def test_embedder_skips_corrupt_sqlite_blob_and_recomputes(tmp_path: Path) -> None:
    cache_dir = tmp_path / "corrupt"
    calls = 0

    def _encode(texts: list[str]) -> list[list[float]]:
        nonlocal calls
        calls += 1
        return [[1.0, 2.0] for _ in texts]

    with Embedder("BAAI/bge-m3", cache_dir=cache_dir, encode_fn=_encode) as emb:
        key_bad_len = emb._cache_key(emb._format_text("bad-len", is_query=False))
        key_nan = emb._cache_key(emb._format_text("bad-nan", is_query=False))
        assert emb._conn is not None
        emb._conn.execute(
            "INSERT INTO embeddings (key, dim, vec) VALUES (?, ?, ?)",
            (key_bad_len, 2, b"short"),
        )
        emb._conn.execute(
            "INSERT INTO embeddings (key, dim, vec) VALUES (?, ?, ?)",
            (key_nan, 2, struct.pack("<2f", float("nan"), 1.0)),
        )
        emb._conn.commit()

        vecs = emb.embed(["bad-len", "bad-nan"])

    assert calls == 1
    assert len(vecs) == 2
    assert vecs[0] == pytest.approx([1.0 / math.sqrt(5.0), 2.0 / math.sqrt(5.0)], rel=1e-5)
