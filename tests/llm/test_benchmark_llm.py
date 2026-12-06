from pathlib import Path

from ctut_rag.ingest.models import Chunk
from scripts import benchmark_llm
from scripts.benchmark_llm import (
    build_rag_messages,
    load_default_question,
    parse_args,
    parse_tasklist_ollama_ram_mb,
    summarize_ollama_response,
)


def _sample_chunk(idx: int, words: int, *, effective: bool = True, doc_id: str = "doc-a") -> Chunk:
    body = " ".join(f"tu{idx}_{i}" for i in range(words))
    return Chunk(
        id=f"{doc_id}-{idx}",
        doc_id=doc_id,
        text=body,
        title=f"Quy chế {doc_id}",
        article=f"Điều {idx}",
        page=idx,
        effective=effective,
    )


def test_build_rag_messages_respects_effective_doc_and_word_target() -> None:
    chunks = [
        _sample_chunk(1, 200, effective=False, doc_id="doc-target"),
        _sample_chunk(2, 500, effective=True, doc_id="doc-target"),
        _sample_chunk(3, 500, effective=True, doc_id="doc-target"),
        _sample_chunk(4, 500, effective=True, doc_id="doc-target"),
        _sample_chunk(5, 300, effective=True, doc_id="doc-other"),
    ]

    messages, count, total_words = build_rag_messages(
        "Học phần tốt nghiệp yêu cầu gì?",
        chunks,
        doc_id="doc-target",
        target_words=1150,
    )

    assert len(messages) == 2
    assert messages[0].role == "system"
    assert messages[1].role == "user"
    assert count == 2
    assert total_words <= 1150
    assert "doc-other" not in messages[1].content
    assert "Điều 1" not in messages[1].content


def test_summarize_ollama_response_computes_rates_and_durations() -> None:
    payload = {
        "model": "qwen2.5:7b-instruct",
        "load_duration": 2_500_000_000,
        "prompt_eval_count": 2000,
        "prompt_eval_duration": 20_000_000_000,
        "eval_count": 150,
        "eval_duration": 50_000_000_000,
        "total_duration": 72_500_000_000,
    }

    summary = summarize_ollama_response(payload, wall_latency_s=73.0, peak_ram_mb=5120.5)

    assert summary["load_s"] == 2.5
    assert summary["prompt_eval_count"] == 2000
    assert summary["prompt_eval_tok_s"] == 100.0
    assert summary["eval_count"] == 150
    assert summary["decode_tok_s"] == 3.0
    assert summary["total_s"] == 72.5
    assert summary["wall_latency_s"] == 73.0
    assert summary["peak_ram_mb"] == 5120.5


def test_parse_tasklist_ram_and_load_default_question(tmp_path: Path) -> None:
    csv_text = (
        '"chrome.exe","1000","Console","1","250,000 K"\n'
        '"ollama.exe","2000","Console","1","102,400 K"\n'
        '"llama-server.exe","3000","Console","1","4,194,304 K"\n'
    )
    assert parse_tasklist_ollama_ram_mb(csv_text) == (102_400 + 4_194_304) / 1024.0

    seed = tmp_path / "seed.txt"
    seed.write_text("\n1: Hỏi về học bổng?\n2: Câu sau\n", encoding="utf-8")
    assert load_default_question(seed) == "Hỏi về học bổng?"


def test_build_rag_messages_budget_includes_prompt_wrapper_words(
    monkeypatch,
) -> None:
    monkeypatch.setattr(benchmark_llm, "SYSTEM_PROMPT", "sys")
    chunks = [
        Chunk(
            id=f"doc-a-{idx}",
            doc_id="doc-a",
            text=" ".join(f"w{idx}_{i}" for i in range(10)),
            title="T",
            effective=True,
        )
        for idx in (1, 2)
    ]

    # Wrapper costs 9 words (5 + 4) + system 1 + question 1 = 11; a block costs 12.
    # Budget 30 fits only one block with wrapper accounting (11 + 12 = 23, next = 35).
    messages, count, total_words = build_rag_messages(
        "q", chunks, doc_id="doc-a", target_words=30
    )

    assert count == 1
    assert total_words == 23
    assert total_words <= 30
    assert "[2]" not in messages[1].content


def test_parse_args_defaults_to_2000_token_prompt_target() -> None:
    assert parse_args([]).target_words == 1500
