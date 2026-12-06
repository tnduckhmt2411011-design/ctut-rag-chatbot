import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMError, LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.store import RetrievedChunk
from eval.judge import judge_faithfulness, parse_faithfulness_json
from eval.run_eval import (
    run_generate_stage,
    run_retrieve_stage,
    run_score_stage,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _sample_retrieved_chunk(doc_id: str = "doc-1", article: str = "Điều 8") -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=f"{doc_id}:0",
            doc_id=doc_id,
            text=f"{article}: Sinh viên đạt điểm chữ A+ quy đổi 4.0.",
            title="Quy chế đào tạo CTUT 2025",
            article=article,
            page=11,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url="https://ctuet.edu.vn/qc.pdf",
        ),
        score=0.90,
    )


class FakeRetriever:
    def __init__(self, mapping: dict[str, list[RetrievedChunk]]) -> None:
        self._mapping = mapping
        self.calls: list[tuple[str, int, int | None]] = []

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        self.calls.append((query, k, cohort))
        return list(self._mapping.get(query, [])[:k])


class FakeLLM:
    def __init__(self, model_name: str, replies: list[str] | None = None) -> None:
        self._model_name = model_name
        self._replies = list(replies or ["Theo quy chế [1]."])
        self.calls: list[list[Message]] = []

    @property
    def model_id(self) -> str:
        return self._model_name

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del tools
        self.calls.append(list(messages))
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        return LLMResponse(
            text=reply,
            tool_calls=[],
            latency_s=0.05,
            input_tokens=20,
            output_tokens=10,
            model=self._model_name,
            thinking_tokens=4,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        yield self._replies[0]


def test_score_rejects_judge_equal_to_generator(tmp_path: Path) -> None:
    for backend, model_id in (
        ("gemini", "gemini/gemini-3-flash-preview"),
        ("ollama", "ollama/qwen2.5:7b-instruct"),
    ):
        answers_path = tmp_path / f"answers_{backend}.jsonl"
        _write_jsonl(
            answers_path,
            [
                {
                    "id": "q1",
                    "split": "dev",
                    "category": "policy",
                    "question": "Thang điểm A+?",
                    "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                    "should_refuse": False,
                    "refused": False,
                    "answer": "Điểm A+ là 4.0 [1].",
                    "contexts": ["Điều 8: Sinh viên đạt điểm chữ A+ quy đổi 4.0."],
                    "retrieved_chunks": [],
                    "generator": model_id,
                    "generator_backend": backend,
                    "latency_s": 0.1,
                }
            ],
        )
        judge = FakeLLM(model_id)
        with pytest.raises(ValueError, match="chấm chéo|khác"):
            run_score_stage(
                answers_path,
                tmp_path / f"report_{backend}.md",
                judge_backend=backend,
                judge_llm=judge,
            )
        assert judge.calls == []


def test_stage_score_does_not_call_retrieval_or_generator(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers_path = tmp_path / "answers_gemini.jsonl"
    _write_jsonl(
        answers_path,
        [
            {
                "id": "q1",
                "split": "dev",
                "category": "policy",
                "question": "Điểm A+ quy đổi bao nhiêu?",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "refused": False,
                "answer": "Điểm A+ quy đổi thành 4.0 [1].",
                "contexts": ["Điều 8: Sinh viên đạt điểm chữ A+ quy đổi 4.0."],
                "retrieved_chunks": [
                    {
                        "id": "doc-1:0",
                        "doc_id": "doc-1",
                        "text": "Điều 8: Sinh viên đạt điểm chữ A+ quy đổi 4.0.",
                        "title": "Quy chế 2025",
                        "article": "Điều 8",
                        "page": 11,
                        "effective": True,
                        "score": 0.90,
                    }
                ],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "latency_s": 1.2,
                "input_tokens": 100,
                "output_tokens": 20,
            }
        ],
    )

    def _forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("Score stage must not invoke retrieval or generator")

    monkeypatch.setattr("eval.run_eval.run_retrieve_stage", _forbidden)
    monkeypatch.setattr("eval.run_eval.run_generate_stage", _forbidden)

    judge = FakeLLM("ollama/qwen2.5:7b-instruct", replies=['{"faithful": true}'])
    report_path = tmp_path / "reports" / "baseline.md"
    result = run_score_stage(
        answers_path,
        report_path,
        judge_backend="ollama",
        cache_path=tmp_path / "judge_cache.jsonl",
        judge_llm=judge,
    )

    assert len(judge.calls) == 1
    assert result["faithfulness"] == pytest.approx(1.0)
    assert result["recall_at_5"] == pytest.approx(1.0)
    assert report_path.is_file()


def test_stage_retrieve_outputs_recall_and_mrr_without_llm_generate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    goldset_path = tmp_path / "goldset.jsonl"
    _write_jsonl(
        goldset_path,
        [
            {
                "id": "q1",
                "split": "dev",
                "category": "policy",
                "question": "Thang điểm A+?",
                "history": [],
                "answer": "4.0",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "expected_tool": None,
                "expected_value": None,
                "variant_of": None,
            },
            {
                "id": "q2",
                "split": "dev",
                "category": "out_of_scope",
                "question": "Quán cơm gần trường?",
                "history": [],
                "answer": "",
                "gold_refs": [],
                "should_refuse": True,
                "expected_tool": None,
                "expected_value": None,
                "variant_of": None,
            },
            {
                "id": "q3",
                "split": "test",
                "category": "policy",
                "question": "Câu test bị khóa?",
                "history": [],
                "answer": "",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "expected_tool": None,
                "expected_value": None,
                "variant_of": None,
            },
        ],
    )

    def _forbidden_make_client(*args: object, **kwargs: object) -> object:
        raise AssertionError("Retrieve stage must not call LLM client")

    monkeypatch.setattr("eval.run_eval.make_client", _forbidden_make_client)

    retriever = FakeRetriever({"Thang điểm A+?": [_sample_retrieved_chunk("doc-1", "Điều 8")]})
    out_path = tmp_path / "contexts.jsonl"
    summary = run_retrieve_stage(
        goldset_path,
        out_path,
        split="dev",
        top_k=5,
        retriever=retriever,
    )

    assert summary["recall_at_5"] == pytest.approx(1.0)
    assert summary["mrr"] == pytest.approx(1.0)
    assert summary["eligible_count"] == 1
    assert summary["ignored_count"] == 1
    rows = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in rows] == ["q1", "q2"]


def test_report_header_contains_git_sha_models_and_config(tmp_path: Path) -> None:
    answers_path = tmp_path / "answers_gemini.jsonl"
    _write_jsonl(
        answers_path,
        [
            {
                "id": "q1",
                "split": "dev",
                "category": "policy",
                "question": "Thang điểm A+?",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "refused": False,
                "answer": "Điểm A+ là 4.0 [1].",
                "contexts": ["Điều 8: Sinh viên đạt điểm chữ A+ quy đổi 4.0."],
                "retrieved_chunks": [
                    {
                        "id": "doc-1:0",
                        "doc_id": "doc-1",
                        "text": "Điều 8: Sinh viên đạt điểm chữ A+ quy đổi 4.0.",
                        "title": "Quy chế 2025",
                        "article": "Điều 8",
                        "page": 11,
                        "effective": True,
                        "score": 0.90,
                    }
                ],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "embed_model": "intfloat/multilingual-e5-small",
                "top_k": 5,
                "rerank_candidates": 30,
                "min_score": 0.35,
                "latency_s": 1.0,
            }
        ],
    )
    judge = FakeLLM("ollama/qwen2.5:7b-instruct", replies=['{"faithful": true}'])
    report_path = tmp_path / "baseline.md"
    run_score_stage(
        answers_path,
        report_path,
        judge_backend="ollama",
        chunk_max_tokens=500,
        rerank_model="none",
        judge_llm=judge,
    )

    text = report_path.read_text(encoding="utf-8")
    for token in (
        "git_sha",
        "intfloat/multilingual-e5-small",
        "rerank_model",
        "gemini/gemini-3-flash-preview",
        "ollama/qwen2.5:7b-instruct",
        "max_tokens",
        "500",
        "top_k",
        "rerank_candidates",
        "min_score",
        "0.35",
        "split",
        "dev",
    ):
        assert token in text


def test_generate_stage_resumes_and_skips_done_items(tmp_path: Path) -> None:
    contexts_path = tmp_path / "contexts.jsonl"
    chunk_dict = {
        "id": "doc-1:0",
        "doc_id": "doc-1",
        "text": "Điều 8: Sinh viên đạt điểm chữ A+ quy đổi 4.0.",
        "title": "Quy chế 2025",
        "article": "Điều 8",
        "page": 11,
        "effective": True,
        "score": 0.91,
    }
    _write_jsonl(
        contexts_path,
        [
            {
                "id": "q1",
                "split": "dev",
                "category": "policy",
                "question": "Câu 1?",
                "history": [],
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "retrieved_chunks": [chunk_dict],
            },
            {
                "id": "q2",
                "split": "dev",
                "category": "policy",
                "question": "Câu 2?",
                "history": [],
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "retrieved_chunks": [chunk_dict],
            },
        ],
    )
    out_path = tmp_path / "answers_gemini.jsonl"
    _write_jsonl(
        out_path,
        [
            {
                "id": "q1",
                "split": "dev",
                "category": "policy",
                "question": "Câu 1?",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "refused": False,
                "answer": "Đã xong trước [1].",
                "contexts": [chunk_dict["text"]],
                "retrieved_chunks": [chunk_dict],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "latency_s": 0.5,
            }
        ],
    )

    llm = FakeLLM("gemini/gemini-3-flash-preview", replies=["Câu trả lời mới [1]."])
    run_generate_stage(
        contexts_path,
        out_path,
        backend="gemini",
        cache_path=tmp_path / "gen_cache.jsonl",
        min_score=0.35,
        llm=llm,
    )

    assert len(llm.calls) == 1
    assert "Câu 2?" in llm.calls[0][-1].content
    rows = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in rows] == ["q1", "q2"]


def test_judge_faithfulness_parses_plain_and_fenced_json_and_rejects_non_bool() -> None:
    assert parse_faithfulness_json('{"faithful": true}') is True
    assert parse_faithfulness_json('```json\n{"faithful": false}\n```') is False
    assert parse_faithfulness_json('Kết luận: {"faithful": true} hoàn toàn hợp lệ.') is True
    with pytest.raises(ValueError):
        parse_faithfulness_json('{"faithful": "yes"}')
    with pytest.raises(ValueError):
        parse_faithfulness_json("không có json")

    judge = FakeLLM("ollama/qwen2.5:7b-instruct", replies=['```json\n{"faithful": true}\n```'])
    assert judge_faithfulness("Điểm A+ là 4.0 [1].", ["Điểm A+ quy đổi 4.0."], judge) is True


def test_retrieve_stage_blocks_test_split_without_explicit_flag(tmp_path: Path) -> None:
    goldset_path = tmp_path / "goldset.jsonl"
    _write_jsonl(goldset_path, [])
    with pytest.raises(ValueError, match="test"):
        run_retrieve_stage(
            goldset_path,
            tmp_path / "contexts.jsonl",
            split="test",
            retriever=FakeRetriever({}),
        )


def test_score_reports_true_and_false_refusals_and_top_k(tmp_path: Path) -> None:
    answers_path = tmp_path / "answers_gemini.jsonl"
    chunk = {
        "id": "doc-1:0",
        "doc_id": "doc-1",
        "text": "Điều 8: Điểm chữ A+ quy đổi thành 4.0.",
        "title": "Quy chế 2025",
        "article": "Điều 8",
        "page": 11,
        "effective": True,
        "score": 0.90,
    }
    _write_jsonl(
        answers_path,
        [
            {
                "id": "in_scope_answered",
                "split": "dev",
                "category": "policy",
                "question": "Thang điểm A+?",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "refused": False,
                "answer": "Điểm A+ quy đổi 4.0 [1].",
                "contexts": [chunk["text"]],
                "retrieved_chunks": [chunk],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "top_k": 3,
                "latency_s": 0.5,
            },
            {
                "id": "in_scope_false_refusal",
                "split": "dev",
                "category": "policy",
                "question": "Học bổng KKHT?",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "refused": True,
                "answer": "Không tìm thấy.",
                "contexts": [chunk["text"]],
                "retrieved_chunks": [chunk],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "top_k": 3,
                "latency_s": 0.5,
            },
            {
                "id": "oos_missed",
                "split": "dev",
                "category": "out_of_scope",
                "question": "Quên mật khẩu OneUni?",
                "gold_refs": [],
                "should_refuse": True,
                "refused": False,
                "answer": "Vui lòng liên hệ trung tâm.",
                "contexts": [chunk["text"]],
                "retrieved_chunks": [chunk],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "top_k": 3,
                "latency_s": 0.5,
            },
            {
                "id": "oos_refused",
                "split": "dev",
                "category": "out_of_scope",
                "question": "Điểm cá nhân của em?",
                "gold_refs": [],
                "should_refuse": True,
                "refused": True,
                "answer": "Từ chối.",
                "contexts": [chunk["text"]],
                "retrieved_chunks": [chunk],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "top_k": 3,
                "latency_s": 0.5,
            },
        ],
    )
    judge = FakeLLM(
        "ollama/qwen2.5:7b-instruct",
        replies=['{"faithful": true}', '{"faithful": false}'],
    )
    report_path = tmp_path / "baseline.md"
    summary = run_score_stage(
        answers_path,
        report_path,
        judge_backend="ollama",
        judge_llm=judge,
    )

    assert summary["top_k"] == 3
    assert summary["expected_refusals"] == 2
    assert summary["true_refusals"] == 1
    assert summary["false_refusals"] == 1
    assert summary["actual_refusals"] == 2
    assert summary["refusal_accuracy"] == pytest.approx(0.5)
    report_text = report_path.read_text(encoding="utf-8")
    assert "TP=1/2" in report_text
    assert "FP=1" in report_text


def test_score_propagates_llm_error_without_swallowing(tmp_path: Path) -> None:
    class FailingLLM(FakeLLM):
        def generate(
            self,
            messages: list[Message],
            tools: list[ToolSpec] | None = None,
        ) -> LLMResponse:
            del messages, tools
            raise LLMError("Ollama unreachable")

    answers_path = tmp_path / "answers_gemini.jsonl"
    _write_jsonl(
        answers_path,
        [
            {
                "id": "q1",
                "split": "dev",
                "category": "policy",
                "question": "Câu 1?",
                "gold_refs": [{"doc_id": "doc-1", "article": "Điều 8"}],
                "should_refuse": False,
                "refused": False,
                "answer": "Trả lời [1].",
                "contexts": ["Ngữ cảnh."],
                "retrieved_chunks": [],
                "generator": "gemini/gemini-3-flash-preview",
                "generator_backend": "gemini",
                "latency_s": 0.2,
            }
        ],
    )
    with pytest.raises(LLMError, match="Ollama unreachable"):
        run_score_stage(
            answers_path,
            tmp_path / "report.md",
            judge_backend="ollama",
            judge_llm=FailingLLM("ollama/qwen2.5:7b-instruct"),
        )
