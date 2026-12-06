from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.bm25 import Bm25Index, strip_vietnamese_accents, tokenize_vi


def _chunk(
    chunk_id: str,
    text: str,
    *,
    effective: bool = True,
    cohort_from: int | None = None,
    cohort_to: int | None = None,
) -> Chunk:
    return Chunk(
        id=chunk_id,
        doc_id=chunk_id.split(":", 1)[0],
        text=text,
        title="Quy định CTUT",
        article="Điều 1",
        page=1,
        effective=effective,
        issued_date=date(2025, 4, 3),
        source_url="https://ctuet.edu.vn/doc.pdf",
        cohort_from=cohort_from,
        cohort_to=cohort_to,
    )


def test_tokenize_vi_keeps_compound_words() -> None:
    tokens = tokenize_vi("Quy định mức đóng học phí và bảo lưu năm học 2025.")
    assert "học_phí" in tokens
    assert "hoc_phi" in tokens
    assert "hoc" in tokens
    assert "phi" in tokens
    assert "bảo_lưu" in tokens
    assert "bao_luu" in tokens
    folded = strip_vietnamese_accents("Quy định đóng học phí QĐ 336")
    assert folded == "Quy dinh dong hoc phi QD 336"


def test_bm25_ranks_exact_term_first() -> None:
    chunks = [
        _chunk("c1:0", "Hướng dẫn khám sức khỏe sinh viên năm thứ nhất đầu khóa học."),
        _chunk("c2:0", "Quy chế đào tạo đại học QĐ 336/2025 quy định tính điểm học phần."),
        _chunk("c3:0", "Học bổng khuyến khích học tập xét theo từng học kỳ chính."),
    ]
    index = Bm25Index()
    index.build(chunks)

    hits_code = index.search("336/2025", k=3)
    assert hits_code
    assert hits_code[0].chunk.id == "c2:0"

    hits_hb = index.search("học bổng khuyến khích", k=3)
    assert hits_hb
    assert hits_hb[0].chunk.id == "c3:0"


def test_bm25_unaccented_query_matches_accented_text() -> None:
    chunks = [
        _chunk("c1:0", "Quy định đóng học phí theo từng tín chỉ của sinh viên chính quy."),
        _chunk("c2:0", "Thủ tục đăng ký bảo lưu kết quả học tập tạm thời."),
        _chunk("c3:0", "Chuẩn đầu ra ngoại ngữ TOEIC 450 điểm."),
    ]
    index = Bm25Index()
    index.build(chunks)

    hits_fee = index.search("hoc phi tin chi", k=3)
    assert hits_fee
    assert hits_fee[0].chunk.id == "c1:0"

    hits_defer = index.search("dang ky bao luu", k=3)
    assert hits_defer
    assert hits_defer[0].chunk.id == "c2:0"


def test_bm25_respects_effective_cohort_and_empty_inputs() -> None:
    chunks = [
        _chunk("expired:0", "Mức học phí cũ năm 2022.", effective=False),
        _chunk("k21:0", "Quy định học phí khóa 2021-2024.", cohort_from=2021, cohort_to=2024),
        _chunk("k25:0", "Quy định học phí từ khóa 2025.", cohort_from=2025, cohort_to=None),
    ]
    index = Bm25Index()
    assert index.search("học phí", k=5) == []

    index.build(chunks)
    assert index.search("   ", k=5) == []
    assert index.search("học phí", k=0) == []

    eff_hits = index.search("học phí", k=5, only_effective=True)
    assert {h.chunk.id for h in eff_hits} == {"k21:0", "k25:0"}

    all_hits = index.search("học phí", k=5, only_effective=False)
    assert {h.chunk.id for h in all_hits} == {"expired:0", "k21:0", "k25:0"}

    k23_hits = index.search("học phí", k=5, cohort=2023)
    assert [h.chunk.id for h in k23_hits] == ["k21:0"]

    k25_hits = index.search("học phí", k=5, cohort=2025)
    assert [h.chunk.id for h in k25_hits] == ["k25:0"]

    with pytest.raises(ValueError):
        index.search("học phí", k=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        index.search("học phí", k=3, cohort=False)  # type: ignore[arg-type]


def test_bm25_token_cache_persists_and_invalidates_on_text_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctut_rag.retrieval.bm25 as bm25_mod

    cache_file = tmp_path / "bm25_tokens.json"
    empty_idx = Bm25Index([], cache_path=cache_file)
    assert empty_idx.size == 0
    assert not cache_file.exists()

    chunks = [
        _chunk("c1:0", "Mức học phí đại học chính quy là 621.000 đồng."),
        _chunk("c2:0", "Điều kiện học bổng khuyến khích học tập."),
    ]
    idx1 = Bm25Index()
    idx1.build(chunks, cache_path=cache_file)
    assert cache_file.is_file()
    expected_hits = idx1.search("học phí", k=2)

    # Warm cache: tokenize_vi must NOT be called for chunk building on unchanged chunks
    real_tokenize = bm25_mod.tokenize_vi
    seen_texts: list[str] = []

    def _spy_tokenize(text: str) -> list[str]:
        seen_texts.append(text)
        return real_tokenize(text)

    monkeypatch.setattr(bm25_mod, "tokenize_vi", _spy_tokenize)
    idx2 = Bm25Index()
    idx2.build(chunks, cache_path=cache_file)
    assert seen_texts == []
    assert [r.chunk.id for r in idx2.search("học phí", k=2)] == [r.chunk.id for r in expected_hits]

    # Modify 1 chunk -> only changed chunk is re-tokenized
    seen_texts.clear()
    updated = [
        chunks[0],
        _chunk("c2:0", "Quy định bảo lưu kết quả học tập tạm thời."),
    ]
    idx2.build(updated, cache_path=cache_file)
    assert seen_texts == ["Quy định bảo lưu kết quả học tập tạm thời."]

    # Corrupt cache file -> falls back cleanly and rebuilds without crashing
    cache_file.write_text("{corrupt-json", encoding="utf-8")
    seen_texts.clear()
    idx3 = Bm25Index(updated, cache_path=cache_file)
    assert len(seen_texts) == 2
    assert idx3.search("bảo lưu", k=1)[0].chunk.id == "c2:0"
    assert json_valid(cache_file)


def json_valid(path: Path) -> bool:
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    return isinstance(data, dict) and len(data) >= 2


def test_tokenize_vi_splits_ascii_code_subtokens_and_breaks_bigrams_on_punctuation() -> None:
    ascii_code_tokens = tokenize_vi("238/2025/nd-cp")
    for expected in ("238", "2025", "nd-cp", "nd", "cp"):
        assert expected in ascii_code_tokens
    assert "2025_nd-cp" not in ascii_code_tokens
    assert "238_2025" not in ascii_code_tokens

    dash_tokens = tokenize_vi("qd-dhktcn k21-k24")
    for expected in ("qd", "dhktcn", "k21", "k24"):
        assert expected in dash_tokens

    assert "hoc_phi" not in tokenize_vi("hoc, phi")
    assert "hoc_phi" not in tokenize_vi("hoc. phi")
    assert "hoc_phi" in tokenize_vi("hoc phi")


def test_bm25_handles_punctuation_only_small_corpus_and_invalid_utf8_cache(
    tmp_path: Path,
) -> None:
    # Punctuation-only corpus must not crash with ZeroDivisionError
    punct_idx = Bm25Index([_chunk("p1:0", "... --- ?!"), _chunk("p2:0", "() []")])
    assert punct_idx.size == 2
    assert punct_idx.search("học phí", k=5) == []

    # Small corpus (N=2, df=N) must not invert rank due to negative IDF
    small_chunks = [
        _chunk("low:0", "học phí"),
        _chunk("high:0", "học phí học phí học phí"),
    ]
    small_idx = Bm25Index(small_chunks)
    hits = small_idx.search("học phí", k=2)
    assert [h.chunk.id for h in hits] == ["high:0", "low:0"]
    assert hits[0].score > hits[1].score > 0.0

    # Corrupt non-UTF8 bytes in cache file must recover cleanly
    bad_cache = tmp_path / "bm25_tokens.json"
    bad_cache.write_bytes(b"\xff\xfe\x00\x80not-utf8")
    recovered = Bm25Index(small_chunks, cache_path=bad_cache)
    assert recovered.search("học phí", k=1)[0].chunk.id == "high:0"
    assert json_valid(bad_cache)
