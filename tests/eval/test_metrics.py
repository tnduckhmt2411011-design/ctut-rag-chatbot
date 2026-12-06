import json
import re
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.chunker import chunk_document
from ctut_rag.ingest.models import Chunk, Document, ParsedPage
from ctut_rag.llm.base import ToolCall
from eval.metrics import (
    evaluate_retrieval,
    judge_agreement,
    mean_recall_at_k,
    normalize_text,
    recall_at_k,
    reciprocal_rank,
    ref_matches_chunk,
    refusal_accuracy,
    tool_call_correct,
)
from eval.run_eval import validate_goldset


def _chunk(
    chunk_id: str,
    doc_id: str,
    text: str,
    *,
    article: str | None = None,
) -> Chunk:
    return Chunk(
        id=chunk_id,
        doc_id=doc_id,
        text=text,
        title=f"Văn bản {doc_id}",
        article=article,
        page=1,
        effective=True,
        issued_date=date(2025, 4, 3),
        source_url=f"https://ctuet.edu.vn/{doc_id}.pdf",
    )


def test_recall_at_k_hit_and_miss() -> None:
    chunks = [
        _chunk("d1:0", "doc-1", "Nội dung không liên quan.", article="Điều 1"),
        _chunk("d2:0", "doc-2", "Điều kiện học bổng khuyến khích học tập.", article="Điều 2"),
        _chunk("d3:0", "doc-3", "Quy định rút học phần.", article="Điều 6"),
    ]
    refs = [{"doc_id": "doc-2", "article": "Điều 2", "quote": None}]

    assert recall_at_k(chunks, refs, k=1) == 0.0
    assert recall_at_k(chunks, refs, k=2) == 1.0
    assert recall_at_k(chunks, refs, k=5) == 1.0
    assert recall_at_k(chunks, [{"doc_id": "doc-99", "article": "Điều 1"}], k=5) == 0.0


def test_recall_ignores_out_of_scope_items() -> None:
    c_hit = _chunk("d1:0", "doc-1", "Quy chế đào tạo quy định điểm chữ.", article="Điều 8")
    c_miss = _chunk("d2:0", "doc-2", "Đoạn khác.", article="Điều 1")
    items = [
        {
            "id": "q1",
            "category": "policy",
            "should_refuse": False,
            "retrieved": [c_hit],
            "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
        },
        {
            "id": "q2",
            "category": "out_of_scope",
            "should_refuse": True,
            "retrieved": [c_miss],
            "gold_refs": [],
        },
        {
            "id": "q3",
            "category": "out_of_scope",
            "should_refuse": True,
            "retrieved": [c_miss],
            "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
        },
        {
            "id": "q4",
            "category": "procedure",
            "should_refuse": False,
            "retrieved": [c_miss],
            "gold_refs": [{"doc_id": "doc-9", "article": "Điều 3"}],
        },
    ]

    assert mean_recall_at_k(items, k=5) == pytest.approx(0.5)
    summary = evaluate_retrieval(items, k=5)
    assert summary["eligible_count"] == 2
    assert summary["ignored_count"] == 2
    assert summary["recall_at_k"] == pytest.approx(0.5)
    assert summary["mrr"] == pytest.approx(0.5)


def test_reciprocal_rank_positions() -> None:
    c1 = _chunk("d1:0", "doc-1", "Đoạn 1", article="Điều 1")
    c2 = _chunk("d2:0", "doc-2", "Đoạn 2", article="Điều 2")
    c3 = _chunk("d3:0", "doc-3", "Đoạn 3", article="Điều 3")
    refs = [{"doc_id": "doc-3", "article": "Điều 3"}]

    assert reciprocal_rank([c3, c1, c2], refs) == pytest.approx(1.0)
    assert reciprocal_rank([c1, c2, c3], refs) == pytest.approx(1.0 / 3.0)
    assert reciprocal_rank([c1, c2], refs) == 0.0


def test_refusal_accuracy() -> None:
    pairs = [
        (True, True),
        (True, True),
        (False, False),
        (True, False),
    ]
    assert refusal_accuracy(pairs) == pytest.approx(0.75)
    assert refusal_accuracy([]) == 0.0


def test_gold_ref_matches_after_rechunk() -> None:
    doc = Document(
        doc_id="qc-2025",
        title="Quy chế đào tạo CTUT 2025",
        doc_type="quy_che_dao_tao",
        source_url="https://ctuet.edu.vn/qc-2025.pdf",
        issued_date=date(2025, 4, 3),
        effective=True,
        path="data/raw/quy_che_dao_tao/qc-2025.pdf",
    )
    filler = " ".join(["Nội dung hướng dẫn học phần bắt buộc và tự chọn."] * 35)
    pages = [
        ParsedPage(
            page=1,
            text=(
                "Điều 8. Đánh giá và tính điểm học phần\n"
                f"{filler}\n"
                "Khoản 3. Sinh viên đạt từ 5,0 điểm trở lên mới đủ điều kiện qua môn học phần."
            ),
        )
    ]
    chunks_300 = chunk_document(doc, pages, max_tokens=300, overlap_tokens=30)
    chunks_600 = chunk_document(doc, pages, max_tokens=600, overlap_tokens=40)

    ref_by_quote = {
        "doc_id": "qc-2025",
        "article": None,
        "quote": "Sinh viên đạt từ 5,0 điểm trở lên mới đủ điều kiện qua môn học phần.",
    }
    ref_by_article = {"doc_id": "qc-2025", "article": "Điều 8", "quote": None}

    assert len(chunks_300) > len(chunks_600)
    assert any(ref_matches_chunk(ref_by_quote, c) for c in chunks_300)
    assert any(ref_matches_chunk(ref_by_quote, c) for c in chunks_600)
    assert any(ref_matches_chunk(ref_by_article, c) for c in chunks_300)
    assert any(ref_matches_chunk(ref_by_article, c) for c in chunks_600)


def test_gold_ref_wrong_doc_never_matches() -> None:
    chunk = _chunk(
        "doc-other:0",
        "doc-other",
        "Điều 8. Sinh viên đạt từ 5,0 điểm trở lên mới đủ điều kiện qua môn học phần.",
        article="Điều 8",
    )
    ref = {
        "doc_id": "qc-2025",
        "article": "Điều 8",
        "quote": "Sinh viên đạt từ 5,0 điểm trở lên mới đủ điều kiện qua môn học phần.",
    }
    assert ref_matches_chunk(ref, chunk) is False


def test_tool_call_correct_checks_tool_and_value() -> None:
    calls = [ToolCall(name="compute_gpa", arguments={"courses": []})]

    assert tool_call_correct("compute_gpa", 3.50, calls, "GPA của bạn là 3.50.") is True
    assert tool_call_correct("compute_gpa", 3.50, calls, "GPA của bạn là 3,505.") is True
    assert tool_call_correct("compute_gpa", 3.50, calls, "GPA của bạn là 3.60.") is False
    assert tool_call_correct("check_scholarship", 3.50, calls, "GPA là 3.50.") is False
    assert tool_call_correct("compute_gpa", None, calls, "Đã tính xong.") is True
    assert tool_call_correct(None, None, [], "Trả lời quy chế bình thường.") is True
    assert tool_call_correct(None, None, calls, "Trả lời quy chế.") is False


def test_judge_agreement_fraction() -> None:
    manual = [True, True, False, True, False]
    auto = [True, False, False, True, False]
    assert judge_agreement(manual, auto) == pytest.approx(0.8)

    with pytest.raises(ValueError):
        judge_agreement([True, False], [True])


def test_goldset_file_schema_and_split_hygiene() -> None:
    goldset_path = Path("eval/goldset.jsonl")
    seed_path = Path("eval/questions_seed.txt")
    assert goldset_path.is_file(), "eval/goldset.jsonl must exist"
    items = [
        json.loads(line)
        for line in goldset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    seed_lines = [
        line.strip()
        for line in seed_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    seed_core = [re.sub(r"\s*\(phụ thuộc [^)]+\)\s*$", "", q) for q in seed_lines]

    assert validate_goldset(items, chunks_by_doc=None, seed_questions=seed_lines) == []
    assert validate_goldset(items, chunks_by_doc=None, seed_questions=seed_core) == []
    assert len(items) >= 150

    dev_items = [it for it in items if it["split"] == "dev"]
    test_items = [it for it in items if it["split"] == "test"]
    assert len(dev_items) >= 100
    assert len(test_items) >= 40

    oos_count = sum(1 for it in items if it["category"] == "out_of_scope")
    calc_count = sum(1 for it in items if it["category"] == "calc")
    mt_count = sum(1 for it in items if it["category"] == "multi_turn")
    variant_count = sum(1 for it in items if it["variant_of"] is not None)
    assert oos_count / len(items) >= 0.20
    assert calc_count >= 15
    assert mt_count >= 15
    assert variant_count >= 10

    seed_norm = {normalize_text(q) for q in seed_core}
    assert all(normalize_text(it["question"]) not in seed_norm for it in test_items)
    dev_seed_matches = sum(1 for it in dev_items if normalize_text(it["question"]) in seed_norm)
    dev_seed_vars = sum(
        1
        for it in dev_items
        if isinstance(it["variant_of"], str) and it["variant_of"].startswith("dev-seed-")
    )
    assert (dev_seed_matches + dev_seed_vars) / len(items) >= 0.40
