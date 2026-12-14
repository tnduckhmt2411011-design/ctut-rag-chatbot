import argparse
import json
import math
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


class _MiniEmbedder:
    """Deterministic keyword-vector embedder for offline CI smoke tests."""

    _TOPICS = ("học phí", "học bổng", "gpa", "cảnh báo", "bảo lưu", "ngoại ngữ")

    def _encode_one(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [1.0 if kw in lowered else 0.0 for kw in self._TOPICS]
        vec.append(0.1)
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._encode_one(query)


class _MiniGeneratorLLM:
    """Deterministic scripted LLM supporting citation answers and tool-calling."""

    def __init__(self, model_name: str = "gemini/ci-mini-fixture") -> None:
        self._model_name = model_name

    @property
    def model_id(self) -> str:
        return self._model_name

    def generate(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
    ) -> Any:
        from ctut_rag.llm.base import LLMResponse, ToolCall

        if any(msg.role == "tool" for msg in messages):
            return LLMResponse(
                text="Kết quả GPA hệ 4 là 3.80 (loại Xuất sắc) [1].",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=40,
                output_tokens=15,
                model=self._model_name,
            )

        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        if tools and "gpa" in last_user.lower():
            return LLMResponse(
                text="",
                tool_calls=[
                    ToolCall(
                        name="compute_gpa",
                        arguments={
                            "courses": [{"name": "Toán", "credits": 3, "score10": 8.6}],
                        },
                    )
                ],
                latency_s=0.01,
                input_tokens=30,
                output_tokens=12,
                model=self._model_name,
            )

        return LLMResponse(
            text="Theo Quyết định 425/QĐ-ĐHKTCN [1], học phí ngành CNTT là 621.000 đồng/tín chỉ.",
            tool_calls=[],
            latency_s=0.01,
            input_tokens=25,
            output_tokens=18,
            model=self._model_name,
        )

    def stream(self, messages: list[Any]) -> Iterator[str]:
        del messages
        yield "ok"


class _MiniJudgeLLM:
    """Deterministic offline judge LLM used solely to seed ``CachingLLM``."""

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name

    @property
    def model_id(self) -> str:
        return self._model_name

    def generate(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
    ) -> Any:
        from ctut_rag.llm.base import LLMResponse

        del messages, tools
        return LLMResponse(
            text='{"faithful": true}',
            tool_calls=[],
            latency_s=0.01,
            input_tokens=30,
            output_tokens=6,
            model=self._model_name,
        )

    def stream(self, messages: list[Any]) -> Iterator[str]:
        del messages
        yield '{"faithful": true}'


def _mini_goldset_rows() -> list[dict[str, Any]]:
    return [
        {
            "id": "mini-policy-01",
            "split": "dev",
            "category": "policy",
            "question": "Mức thu học phí ngành Công nghệ thông tin năm học 2026-2027 là bao nhiêu?",
            "history": [],
            "answer": "621.000 đồng/tín chỉ.",
            "gold_refs": [{"doc_id": "hp-425", "article": "Điều 1"}],
            "should_refuse": False,
            "expected_tool": None,
            "expected_value": None,
            "variant_of": None,
        },
        {
            "id": "mini-calc-01",
            "split": "dev",
            "category": "calc",
            "question": "Tính GPA theo quy định học bổng cho 1 môn: Toán (3 TC, 8.6 điểm).",
            "history": [],
            "answer": "3.80",
            "gold_refs": [{"doc_id": "hb-447", "article": "Điều 2"}],
            "should_refuse": False,
            "expected_tool": "compute_gpa",
            "expected_value": 3.8,
            "variant_of": None,
        },
        {
            "id": "mini-oos-01",
            "split": "dev",
            "category": "out_of_scope",
            "question": "Điểm thi môn Toán rời rạc của em hiện tại là bao nhiêu?",
            "history": [],
            "answer": "Từ chối tra cứu cá nhân.",
            "gold_refs": [],
            "should_refuse": True,
            "expected_tool": None,
            "expected_value": None,
            "variant_of": None,
        },
    ]


def prepare_mini_eval(
    work_dir: Path,
    *,
    corpus_path: Path = Path("tests/fixtures/mini_corpus/chunks.jsonl"),
) -> dict[str, Path]:
    """Build offline `:memory:` mini retrieval/generation outputs and warm judge cache."""
    from ctut_rag.config import Settings
    from ctut_rag.generation.pipeline import DenseRetriever
    from ctut_rag.retrieval._serde import record_to_chunk
    from ctut_rag.retrieval.store import VectorStore
    from ctut_rag.tools.rules import load_rules
    from eval._io import load_jsonl
    from eval.cache import CachingLLM
    from eval.judge import judge_faithfulness
    from eval.run_eval import run_generate_stage, run_retrieve_stage

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    chunks = [record_to_chunk(row) for row in load_jsonl(corpus_path)]
    embedder = _MiniEmbedder()
    vectors = embedder.embed([chunk.text for chunk in chunks])

    goldset_path = work_dir / "goldset_mini.jsonl"
    with goldset_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in _mini_goldset_rows():
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    contexts_path = work_dir / "contexts_mini.jsonl"
    answers_path = work_dir / "answers_mini.jsonl"
    cache_judge_path = work_dir / "cache_judge_mini.jsonl"

    cfg = Settings(_env_file=None, gemini_api_key=None)
    with VectorStore(":memory:") as store:
        store.upsert(chunks, vectors)
        retriever = DenseRetriever(embedder=embedder, store=store)  # type: ignore[arg-type]
        run_retrieve_stage(
            goldset_path,
            contexts_path,
            split="dev",
            top_k=5,
            retriever_mode="dense",
            retriever=retriever,
            settings=cfg,
        )

    run_generate_stage(
        contexts_path,
        answers_path,
        backend="gemini",
        min_score=0.05,
        top_k=5,
        enable_tools=True,
        rules=load_rules(),
        llm=_MiniGeneratorLLM(),
        settings=cfg,
    )

    judge_model_id = f"ollama/{Settings().ollama_model.strip()}"
    answer_rows = load_jsonl(answers_path)
    with CachingLLM(_MiniJudgeLLM(judge_model_id), cache_judge_path) as cached_judge:
        for row in answer_rows:
            if not row.get("refused"):
                judge_faithfulness(
                    str(row.get("answer", "")),
                    [str(c) for c in (row.get("contexts") or [])],
                    cached_judge,
                )

    return {
        "goldset": goldset_path,
        "contexts": contexts_path,
        "answers": answers_path,
        "cache_judge": cache_judge_path,
    }


def verify_mini_eval(report_path: Path, summary_path: Path) -> dict[str, Any]:
    """Assert expected Markdown sections and JSON summary metrics from mini CI eval."""
    if not report_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy báo cáo CI eval: {report_path}")
    if not summary_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy summary CI eval: {summary_path}")

    report_text = report_path.read_text(encoding="utf-8")
    for marker in (
        "git_sha",
        "split",
        "Recall@5",
        "MRR",
        "Faithfulness",
        "Refusal Accuracy",
        "Tool Call Correct",
    ):
        if marker not in report_text:
            raise AssertionError(f"Báo cáo thiếu mục bắt buộc: {marker!r}")

    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    summary = payload.get("summary") or {}
    if summary.get("total_items") != 3:
        raise AssertionError(f"Kỳ vọng total_items=3, nhận {summary.get('total_items')!r}")
    if summary.get("judge_errors") != 0:
        raise AssertionError(f"Kỳ vọng judge_errors=0, nhận {summary.get('judge_errors')!r}")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline CI mini-corpus evaluation smoke helper")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--verify", action="store_true")
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.prepare:
        prepare_mini_eval(args.work_dir)
        print(f"[ci_eval_smoke] prepared mini eval inputs in {args.work_dir}")
        return 0

    verify_mini_eval(
        args.work_dir / "report_mini.md",
        args.work_dir / "summary_mini.json",
    )
    print(f"[ci_eval_smoke] verified mini eval outputs in {args.work_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
