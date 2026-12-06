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

    chunks_path = Path("data/index/chunks.jsonl")
    if chunks_path.is_file():
        from ctut_rag.retrieval._serde import record_to_chunk

        chunks_by_doc: dict[str, list[Chunk]] = {}
        with chunks_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    chunk = record_to_chunk(json.loads(line))
                    chunks_by_doc.setdefault(chunk.doc_id, []).append(chunk)
        assert validate_goldset(items, chunks_by_doc=chunks_by_doc, seed_questions=seed_core) == []


def test_is_retrieval_eligible_and_tool_call_edge_cases() -> None:
    from eval.metrics import is_retrieval_eligible

    assert (
        is_retrieval_eligible(
            {"category": "policy", "should_refuse": False, "gold_refs": "bad"}
        )
        is False
    )
    calls = [ToolCall(name="compute_gpa", arguments={})]
    with pytest.raises(ValueError):
        tool_call_correct("compute_gpa", True, calls, "1.0")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        tool_call_correct("compute_gpa", float("nan"), calls, "1.0")


def test_validate_goldset_checks_quote_and_article_independently() -> None:
    chunk = _chunk(
        "doc-1:0",
        "doc-1",
        "Không được mang phương tiện thu, phát, truyên tin vào phòng thi.",
        article="Điều 16",
    )
    by_doc = {"doc-1": [chunk]}
    base_item = {
        "id": "dev-x",
        "split": "dev",
        "category": "policy",
        "question": "Quy định phòng thi?",
        "history": [],
        "answer": "Không mang thiết bị.",
        "gold_refs": [
            {
                "doc_id": "doc-1",
                "article": "Điều 16",
                "quote": "mang phương tiện thu, phát, truyền tin vào phòng thi.",
            }
        ],
        "should_refuse": False,
        "expected_tool": None,
        "expected_value": None,
        "variant_of": None,
    }
    # Quote typo ("truyền tin" vs "truyên tin") MUST fail even when article matches!
    errs = validate_goldset([base_item], chunks_by_doc=by_doc)
    assert any("quote" in e.lower() for e in errs)

    # Dead article ("Điều 14" != "Điều 16") MUST fail even when quote matches!
    dead_art = dict(base_item)
    dead_art["gold_refs"] = [
        {
            "doc_id": "doc-1",
            "article": "Điều 14",
            "quote": "mang phương tiện thu, phát, truyên tin vào phòng thi.",
        }
    ]
    errs_art = validate_goldset([dead_art], chunks_by_doc=by_doc)
    assert any("article" in e.lower() for e in errs_art)


def test_validate_goldset_rejects_invalid_fields() -> None:
    bad_items = [
        {
            "id": "test-leak",
            "split": "test",
            "category": "policy",
            "question": "Câu hỏi hạt giống?",
            "history": [{"role": "invalid", "content": 123}],
            "answer": 999,
            "gold_refs": [{"doc_id": "doc-1", "article": None, "quote": "ngắn"}],
            "should_refuse": False,
            "expected_tool": "",
            "expected_value": True,
            "variant_of": "missing-id",
            "chunk_id": "doc-1:0",
        }
    ]
    errs = validate_goldset(bad_items, seed_questions=["Câu hỏi hạt giống?"])
    assert any("chunk_id" in e for e in errs)
    assert any("test" in e for e in errs)
    assert any("history" in e for e in errs)
    assert any("answer" in e for e in errs)
    assert any("expected_tool" in e for e in errs)
    assert any("expected_value" in e for e in errs)
    assert any("variant_of" in e for e in errs)
    assert any("8 từ" in e for e in errs)

    bad_ref_item = dict(bad_items[0])
    bad_ref_item["id"] = "bad-ref-types"
    bad_ref_item["split"] = "dev"
    bad_ref_item["question"] = "Câu hỏi hợp lệ?"
    bad_ref_item["history"] = []
    bad_ref_item["answer"] = "Hợp lệ."
    bad_ref_item["expected_tool"] = None
    bad_ref_item["expected_value"] = None
    bad_ref_item["variant_of"] = None
    bad_ref_item.pop("chunk_id", None)
    bad_ref_item["gold_refs"] = [
        {
            "doc_id": "doc-1",
            "article": 123,
            "quote": "một hai ba bốn năm sáu bảy tám chín",
        },
        {
            "doc_id": "doc-1",
            "article": "Điều 1",
            "quote": 456,
        },
    ]
    ref_errs = validate_goldset([bad_ref_item])
    assert any("article" in e for e in ref_errs)
    assert any("quote" in e for e in ref_errs)
