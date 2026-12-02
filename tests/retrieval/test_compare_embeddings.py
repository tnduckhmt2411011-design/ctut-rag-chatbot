import json
import sys
import unicodedata
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from compare_embeddings import (  # noqa: E402
    _load_eval_items,
    recall_at_k,
    reciprocal_rank,
    ref_matches_chunk,
)


def _make_chunk(doc_id: str, article: str | None, text: str) -> Chunk:
    return Chunk(
        id=f"{doc_id}:0",
        doc_id=doc_id,
        text=text,
        title="Test doc",
        article=article,
        page=1,
        effective=True,
        issued_date=date(2025, 4, 3),
        source_url="https://ctuet.edu.vn/test.pdf",
    )


def test_ref_matches_chunk_by_article_and_nfc_whitespace_quote() -> None:
    chunk = _make_chunk(
        "qc-2025",
        "Điều 10",
        "Quyết định > Điều 10\nSinh viên bị cảnh báo\n  "
        "học tập nếu tổng số tín chỉ không đạt vượt quá 50%.",
    )
    # Article match succeeds case-insensitively
    assert ref_matches_chunk(
        {"doc_id": "qc-2025", "article": "điều 10", "quote": None},
        chunk,
    )
    # Decomposed NFD quote across newlines matches NFC chunk text
    nfd_quote = unicodedata.normalize(
        "NFD",
        "Sinh viên bị cảnh báo học tập nếu tổng số tín chỉ",
    )
    assert ref_matches_chunk(
        {"doc_id": "qc-2025", "article": None, "quote": nfd_quote},
        chunk,
    )
    # Wrong doc_id never matches even if quote/article matches
    assert not ref_matches_chunk(
        {"doc_id": "other-doc", "article": "Điều 10", "quote": None},
        chunk,
    )


def test_recall_at_k_hits_misses_and_empty_refs() -> None:
    c1 = _make_chunk("d1", "Điều 1", "Nội dung A")
    c2 = _make_chunk("d2", "Điều 2", "Nội dung B")
    c3 = _make_chunk("d3", "Điều 3", "Nội dung C")
    refs = [{"doc_id": "d2", "article": "Điều 2", "quote": None}]

    assert recall_at_k([c1, c2, c3], refs, 1) == 0.0
    assert recall_at_k([c1, c2, c3], refs, 2) == 1.0
    assert recall_at_k([c1, c2, c3], [], 5) == 0.0
    assert recall_at_k([], refs, 5) == 0.0


def test_reciprocal_rank_positions() -> None:
    c1 = _make_chunk("d1", "Điều 1", "A")
    c2 = _make_chunk("d2", "Điều 2", "B")
    c3 = _make_chunk("d3", "Điều 3", "C")
    ref1 = [{"doc_id": "d1", "article": "Điều 1", "quote": None}]
    ref3 = [{"doc_id": "d3", "article": "Điều 3", "quote": None}]
    ref9 = [{"doc_id": "d9", "article": "Điều 9", "quote": None}]

    assert reciprocal_rank([c1, c2, c3], ref1) == 1.0
    assert reciprocal_rank([c1, c2, c3], ref3) == pytest.approx(1.0 / 3.0)
    assert reciprocal_rank([c1, c2, c3], ref9) == 0.0


def test_dev_embed_30_eval_file_schema_and_split() -> None:
    eval_path = Path(__file__).resolve().parents[2] / "eval" / "dev_embed_30.jsonl"
    lines = [ln for ln in eval_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 30

    seen_ids: set[str] = set()
    for line in lines:
        item = json.loads(line)
        assert item["split"] == "dev"
        assert "(phụ thuộc" not in item["question"].lower()
        assert item["id"] not in seen_ids
        seen_ids.add(item["id"])
        assert item["gold_refs"]
        for ref in item["gold_refs"]:
            assert ref["doc_id"]
            has_article = bool(ref.get("article"))
            has_quote = isinstance(ref.get("quote"), str) and len(ref["quote"].split()) >= 8
            assert has_article or has_quote


def test_load_eval_items_rejects_empty_gold_refs(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad_eval.jsonl"
    bad_file.write_text(
        json.dumps(
            {
                "id": "bad-1",
                "split": "dev",
                "question": "Câu hỏi test?",
                "gold_refs": [],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="gold_refs"):
        _load_eval_items(bad_file)
