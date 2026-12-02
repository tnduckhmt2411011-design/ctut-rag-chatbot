import math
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

    assert seen == [["passage: abc"], ["query: abc"]]
    assert p_vec == pytest.approx([0.0, 1.0])
    assert q_vec_1 == pytest.approx([1.0, 0.0])
    assert q_vec_2 == pytest.approx([1.0, 0.0])
    assert e5.cache_hits == 1

    bge_seen: list[list[str]] = []
    with Embedder(
        "BAAI/bge-m3",
        cache_dir=tmp_path / "bge",
        encode_fn=lambda ts: bge_seen.append(list(ts)) or [[1.0, 0.0] for _ in ts],
    ) as bge:
        bge.embed(["abc"])
        bge.embed_query("abc")
    assert bge_seen == [["abc"]]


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
