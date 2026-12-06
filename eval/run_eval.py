import argparse
import json
import math
import subprocess
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import DenseRetriever, RagPipeline, Retriever
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import (
    LLMClient,
    LLMResponse,
    Message,
    ToolCall,
    ToolSpec,
    make_client,
)
from ctut_rag.llm.ollama import OllamaClient
from ctut_rag.retrieval._serde import chunk_to_record, record_to_chunk
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore
from eval.cache import CachingLLM
from eval.judge import judge_faithfulness
from eval.metrics import (
    evaluate_retrieval,
    is_retrieval_eligible,
    normalize_text,
    recall_at_k,
    reciprocal_rank,
    ref_matches_chunk,
    refusal_accuracy,
    tool_call_correct,
)

_VALID_SPLITS = frozenset({"dev", "test", "beta"})
_VALID_CATEGORIES = frozenset({"policy", "procedure", "calc", "out_of_scope", "multi_turn"})


def _git_short_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip() or "unknown"
    except Exception:
        return "unknown"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file JSONL: {path}")
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON không hợp lệ tại {path}:{line_num}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"Mỗi dòng tại {path}:{line_num} phải là JSON object.")
            rows.append(obj)
    return rows


def _append_jsonl_row(path: Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        handle.flush()


def _serialize_retrieved_chunks(items: Sequence[RetrievedChunk]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for item in items:
        rec = chunk_to_record(item.chunk)
        rec["score"] = float(item.score)
        serialized.append(rec)
    return serialized


def _deserialize_retrieved_chunks(records: Sequence[Mapping[str, Any]]) -> list[RetrievedChunk]:
    result: list[RetrievedChunk] = []
    for rec in records:
        chunk = record_to_chunk(rec)
        score = float(rec.get("score", 0.0))
        result.append(RetrievedChunk(chunk=chunk, score=score))
    return result


def validate_goldset(
    items: Sequence[Mapping[str, Any]],
    *,
    chunks_by_doc: Mapping[str, Sequence[Chunk]] | None = None,
    seed_questions: Sequence[str] | None = None,
) -> list[str]:
    """Validate goldset schema, reference integrity, split consistency, and split hygiene."""
    errors: list[str] = []
    seen_ids: dict[str, str] = {}
    required_keys = {
        "id",
        "split",
        "category",
        "question",
        "history",
        "answer",
        "gold_refs",
        "should_refuse",
        "expected_tool",
        "expected_value",
        "variant_of",
    }
    seed_norm = (
        {normalize_text(q) for q in seed_questions if q.strip()} if seed_questions else set()
    )

    for idx, item in enumerate(items, start=1):
        missing = required_keys - set(item.keys())
        if missing:
            errors.append(f"Item #{idx}: thiếu trường {sorted(missing)}")
            continue
        if "chunk_id" in item:
            errors.append(f"Item {item['id']}: cấm chứa khóa chunk_id")

        item_id = item.get("id")
        split = item.get("split")
        category = item.get("category")
        question = item.get("question")
        should_refuse = item.get("should_refuse")
        gold_refs = item.get("gold_refs")

        if not isinstance(item_id, str) or not item_id.strip():
            errors.append(f"Item #{idx}: id không hợp lệ")
            continue
        if item_id in seen_ids:
            errors.append(f"Item {item_id}: trùng id")
        else:
            seen_ids[item_id] = str(split)

        if split not in _VALID_SPLITS:
            errors.append(f"Item {item_id}: split={split!r} không hợp lệ")
        if category not in _VALID_CATEGORIES:
            errors.append(f"Item {item_id}: category={category!r} không hợp lệ")
        if not isinstance(question, str) or not question.strip():
            errors.append(f"Item {item_id}: question rỗng")
        elif split == "test" and seed_norm and normalize_text(question) in seed_norm:
            errors.append(f"Item {item_id}: rò rỉ câu hỏi từ questions_seed.txt vào split='test'")

        if not isinstance(should_refuse, bool):
            errors.append(f"Item {item_id}: should_refuse phải là bool")
        if not isinstance(item.get("history"), list):
            errors.append(f"Item {item_id}: history phải là list")
        if not isinstance(gold_refs, list):
            errors.append(f"Item {item_id}: gold_refs phải là list")
            continue

        if category == "out_of_scope":
            if should_refuse is not True:
                errors.append(f"Item {item_id}: out_of_scope phải có should_refuse=True")
            if gold_refs:
                errors.append(f"Item {item_id}: out_of_scope phải có gold_refs=[]")
        elif not should_refuse and not gold_refs:
            errors.append(f"Item {item_id}: câu không từ chối bắt buộc có >= 1 gold_ref")

        for ref_idx, ref in enumerate(gold_refs, start=1):
            if not isinstance(ref, Mapping):
                errors.append(f"Item {item_id} ref #{ref_idx}: phải là dict")
                continue
            if "chunk_id" in ref:
                errors.append(f"Item {item_id} ref #{ref_idx}: cấm chứa chunk_id")
            doc_id = ref.get("doc_id")
            if not isinstance(doc_id, str) or not doc_id.strip():
                errors.append(f"Item {item_id} ref #{ref_idx}: thiếu doc_id")
                continue
            article = ref.get("article")
            quote = ref.get("quote")
            has_article = isinstance(article, str) and bool(article.strip())
            has_long_quote = isinstance(quote, str) and len(quote.split()) >= 8
            if not (has_article or has_long_quote):
                errors.append(
                    f"Item {item_id} ref #{ref_idx}: phải có article hoặc quote >= 8 từ"
                )
            if chunks_by_doc is not None:
                doc_chunks = chunks_by_doc.get(doc_id, [])
                if not any(ref_matches_chunk(ref, ch) for ch in doc_chunks):
                    errors.append(
                        f"Item {item_id} ref #{ref_idx}: không khớp chunk nào của doc_id={doc_id!r}"
                    )

    for item in items:
        item_id = item.get("id")
        variant_of = item.get("variant_of")
        if variant_of is not None:
            if not isinstance(variant_of, str) or variant_of not in seen_ids:
                errors.append(f"Item {item_id}: variant_of={variant_of!r} không tồn tại")
            elif seen_ids[variant_of] != str(item.get("split")):
                errors.append(
                    f"Item {item_id}: variant_of={variant_of!r} khác split với câu gốc"
                )

    return errors


def _detect_backend(generator: str, explicit_backend: str | None = None) -> str:
    if isinstance(explicit_backend, str) and explicit_backend.strip():
        return explicit_backend.strip().lower()
    lower = generator.strip().lower()
    if lower.startswith("gemini/") or lower.startswith("gemini-"):
        return "gemini"
    if lower.startswith("ollama/") or "qwen" in lower:
        return "ollama"
    raise ValueError(f"Không xác định được backend sinh từ generator={generator!r}.")


class _PrecomputedRetriever:
    """In-memory retriever serving pre-retrieved chunks from ``contexts.jsonl``."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self._chunks = chunks

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        del query, cohort
        return list(self._chunks[:k])


class _UsageTrackingLLM:
    """Thin LLMClient decorator capturing tokens/latency/tool_calls per pipeline call."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.last_response: LLMResponse | None = None

    @property
    def model_id(self) -> str:
        return self.inner.model_id

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        resp = self.inner.generate(messages, tools=tools)
        self.last_response = resp
        return resp

    def stream(self, messages: list[Message]) -> Any:
        return self.inner.stream(messages)


def run_retrieve_stage(
    goldset_path: Path,
    out_path: Path,
    *,
    split: str = "dev",
    top_k: int = 5,
    limit: int | None = None,
    allow_test_split: bool = False,
    retriever: Retriever | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run retrieval stage only (no LLM generate/judge), write ``contexts.jsonl`` & Recall/MRR."""
    if split not in _VALID_SPLITS:
        raise ValueError(f"split không hợp lệ: {split!r}")
    if split == "test" and not allow_test_split:
        raise ValueError(
            "Không được phép chạy --split test trước Task 17 (trừ khi truyền --allow-test-split)."
        )
    if top_k < 1:
        raise ValueError("top_k phải >= 1.")

    cfg = settings or Settings()
    gold_items = [row for row in _load_jsonl(goldset_path) if row.get("split") == split]
    if limit is not None:
        gold_items = gold_items[:limit]

    existing_by_id: dict[str, dict[str, Any]] = {}
    if out_path.is_file():
        for row in _load_jsonl(out_path):
            rid = row.get("id")
            if isinstance(rid, str):
                existing_by_id[rid] = row

    pending = [item for item in gold_items if str(item["id"]) not in existing_by_id]

    if pending:
        with ExitStack() as stack:
            active_retriever = retriever
            if active_retriever is None:
                embedder = stack.enter_context(
                    Embedder(
                        model_name=cfg.embed_model,
                        cache_dir=cfg.index_dir / "embed_cache",
                    )
                )
                store = stack.enter_context(VectorStore(cfg.qdrant_url))
                active_retriever = DenseRetriever(embedder=embedder, store=store)

            for item in pending:
                cohort_raw = item.get("cohort")
                cohort = (
                    cohort_raw
                    if isinstance(cohort_raw, int) and not isinstance(cohort_raw, bool)
                    else None
                )
                retrieved = active_retriever.retrieve(str(item["question"]), k=top_k, cohort=cohort)
                record = {
                    "id": item["id"],
                    "split": item["split"],
                    "category": item["category"],
                    "question": item["question"],
                    "history": item.get("history") or [],
                    "gold_answer": item.get("answer", ""),
                    "gold_refs": item.get("gold_refs") or [],
                    "should_refuse": bool(item.get("should_refuse", False)),
                    "expected_tool": item.get("expected_tool"),
                    "expected_value": item.get("expected_value"),
                    "variant_of": item.get("variant_of"),
                    "cohort": cohort,
                    "embed_model": cfg.embed_model,
                    "top_k": top_k,
                    "rerank_candidates": cfg.rerank_candidates,
                    "retrieved_chunks": _serialize_retrieved_chunks(retrieved),
                }
                _append_jsonl_row(out_path, record)
                existing_by_id[str(item["id"])] = record

    eval_items: list[dict[str, Any]] = []
    for item in gold_items:
        saved = existing_by_id[str(item["id"])]
        retrieved_chunks = [
            rc.chunk for rc in _deserialize_retrieved_chunks(saved["retrieved_chunks"])
        ]
        eval_items.append(
            {
                "id": saved["id"],
                "category": saved["category"],
                "should_refuse": saved["should_refuse"],
                "gold_refs": saved["gold_refs"],
                "retrieved": retrieved_chunks,
            }
        )

    metrics = evaluate_retrieval(eval_items, k=top_k)
    summary = {
        "split": split,
        "top_k": top_k,
        "total_items": len(gold_items),
        "newly_retrieved": len(pending),
        "recall_at_5": metrics["recall_at_k"],
        "mrr": metrics["mrr"],
        "eligible_count": metrics["eligible_count"],
        "ignored_count": metrics["ignored_count"],
    }
    print(
        f"[retrieve] split={split} total={summary['total_items']} "
        f"eligible={summary['eligible_count']} ignored={summary['ignored_count']} "
        f"Recall@{top_k}={summary['recall_at_5']:.4f} MRR={summary['mrr']:.4f}"
    )
    return summary


def run_generate_stage(
    contexts_path: Path,
    out_path: Path,
    *,
    backend: str,
    cache_path: Path | None = None,
    max_rpm: int | None = None,
    limit: int | None = None,
    min_score: float | None = None,
    top_k: int = 5,
    llm: LLMClient | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run generation stage on precomputed contexts with JSONL resume & LLM cache."""
    selected_backend = backend.strip().lower()
    if selected_backend not in ("gemini", "ollama"):
        raise ValueError(f"backend không hợp lệ: {backend!r}")

    cfg = settings or Settings()
    effective_min_score = cfg.min_score if min_score is None else float(min_score)
    context_rows = _load_jsonl(contexts_path)
    if limit is not None:
        context_rows = context_rows[:limit]

    done_ids: set[str] = set()
    if out_path.is_file():
        for row in _load_jsonl(out_path):
            rid = row.get("id")
            if isinstance(rid, str):
                done_ids.add(rid)

    pending = [row for row in context_rows if str(row["id"]) not in done_ids]
    generated_count = 0

    if pending:
        with ExitStack() as stack:
            base_llm = llm
            if base_llm is None:
                base_llm = make_client(cfg, backend=selected_backend)
                close_fn = getattr(base_llm, "close", None)
                if callable(close_fn):
                    stack.callback(close_fn)
            active_llm: LLMClient
            if cache_path is not None:
                active_llm = stack.enter_context(CachingLLM(base_llm, cache_path, max_rpm=max_rpm))
            else:
                active_llm = base_llm

            for row in pending:
                retrieved = _deserialize_retrieved_chunks(row.get("retrieved_chunks") or [])
                tracker = _UsageTrackingLLM(active_llm)
                pipeline = RagPipeline(
                    retriever=_PrecomputedRetriever(retrieved),
                    llm=tracker,
                    min_score=effective_min_score,
                    top_k=top_k,
                    rerank_candidates=int(row.get("rerank_candidates", cfg.rerank_candidates)),
                )
                history = [
                    Message(role=m["role"], content=m["content"])
                    for m in (row.get("history") or [])
                    if isinstance(m, Mapping) and m.get("role") in ("user", "assistant")
                ]
                cohort_raw = row.get("cohort")
                cohort = (
                    cohort_raw
                    if isinstance(cohort_raw, int) and not isinstance(cohort_raw, bool)
                    else None
                )
                t0 = time.perf_counter()
                ans = pipeline.answer(str(row["question"]), history=history, cohort=cohort)
                wall_s = time.perf_counter() - t0
                resp = tracker.last_response

                selected_chunks = retrieved[:top_k]
                out_row = {
                    "id": row["id"],
                    "split": row["split"],
                    "category": row["category"],
                    "question": row["question"],
                    "history": row.get("history") or [],
                    "gold_answer": row.get("gold_answer", ""),
                    "gold_refs": row.get("gold_refs") or [],
                    "should_refuse": bool(row.get("should_refuse", False)),
                    "expected_tool": row.get("expected_tool"),
                    "expected_value": row.get("expected_value"),
                    "variant_of": row.get("variant_of"),
                    "answer": ans.text,
                    "refused": ans.refused,
                    "sources": [
                        {
                            "doc_id": s.doc_id,
                            "title": s.title,
                            "article": s.article,
                            "page": s.page,
                            "source_url": s.source_url,
                            "snippet": s.snippet,
                            "cited": s.cited,
                        }
                        for s in ans.sources
                    ],
                    "contexts": [rc.chunk.text for rc in selected_chunks],
                    "retrieved_chunks": row.get("retrieved_chunks") or [],
                    "generator": active_llm.model_id,
                    "generator_backend": selected_backend,
                    "embed_model": row.get("embed_model", cfg.embed_model),
                    "top_k": int(row.get("top_k", top_k)),
                    "rerank_candidates": int(row.get("rerank_candidates", cfg.rerank_candidates)),
                    "min_score": effective_min_score,
                    "latency_s": round(resp.latency_s if resp is not None else wall_s, 4),
                    "input_tokens": resp.input_tokens if resp is not None else None,
                    "output_tokens": resp.output_tokens if resp is not None else None,
                    "thinking_tokens": resp.thinking_tokens if resp is not None else None,
                    "tool_calls": [
                        {"name": tc.name, "arguments": tc.arguments}
                        for tc in (resp.tool_calls if resp is not None else [])
                    ],
                }
                _append_jsonl_row(out_path, out_row)
                generated_count += 1

    return {
        "total_contexts": len(context_rows),
        "skipped_existing": len(context_rows) - len(pending),
        "generated": generated_count,
        "backend": selected_backend,
    }


def _percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return ordered[idx]


def format_eval_report(summary: Mapping[str, Any], header: Mapping[str, Any]) -> str:
    """Format a transparent baseline/experiment Markdown evaluation report."""
    recall_note = (
        f"`n={summary['retrieval_eligible']}` câu hợp lệ "
        f"(bỏ `{summary['retrieval_ignored']}` câu ngoài phạm vi)"
    )
    faith_cell = (
        f"**{summary['faithfulness'] * 100:.2f}%** | "
        f"`{summary['faithful_count']}/{summary['judged_count']}` câu trả lời không từ chối"
        if summary["faithfulness"] is not None
        else "– | Chưa có câu trả lời được chấm"
    )
    if summary["judge_errors"]:
        faith_cell += f" (lỗi parse judge: {summary['judge_errors']})"
    refusal_cell = (
        f"**{summary['refusal_accuracy'] * 100:.2f}%** | "
        f"`n={summary['total_items']}` (TP={summary['true_refusals']}/"
        f"{summary['expected_refusals']} câu cần từ chối, "
        f"FP={summary['false_refusals']} từ chối nhầm)"
    )
    tool_cell = (
        f"**{summary['tool_call_correct'] * 100:.2f}%** | "
        f"`n={summary['calc_count']}` câu `calc`"
        if summary["tool_call_correct"] is not None
        else "– | Không có câu `calc`"
    )
    lat_cell = (
        f"`{summary['latency_avg_s']:.3f}s` / "
        f"`{summary['latency_p50_s']:.3f}s` / "
        f"`{summary['latency_p95_s']:.3f}s`"
        if summary["latency_avg_s"] is not None
        else "–"
    )
    tok_cell = (
        f"`{summary['input_tokens']:,}` / `{summary['output_tokens']:,}` / "
        f"`{summary['thinking_tokens']:,}`"
    )

    lines = [
        f"# Báo cáo Đánh giá RAG (`split={header['split']}`)",
        "",
        "## Cấu hình & Siêu dữ liệu tái lập",
        f"- **git_sha:** `{header['git_sha']}`",
        f"- **split:** `{header['split']}`",
        f"- **embed_model:** `{header['embed_model']}`",
        f"- **rerank_model:** `{header['rerank_model']}`",
        f"- **generator:** `{header['generator']}`",
        f"- **judge:** `{header['judge']}`",
        f"- **max_tokens (chunk):** `{header['max_tokens']}`",
        f"- **top_k:** `{header['top_k']}`",
        f"- **rerank_candidates:** `{header['rerank_candidates']}`",
        f"- **min_score:** `{header['min_score']}`",
        "",
        "## Tổng hợp chỉ số chính",
        "",
        "| Chỉ số | Giá trị | Ghi chú |",
        "|---|---:|---|",
        f"| Recall@{header['top_k']} | **{summary['recall_at_5'] * 100:.2f}%** | {recall_note} |",
        f"| MRR | **{summary['mrr']:.4f}** | Mean Reciprocal Rank trên tập hợp lệ |",
        f"| Faithfulness (Judge: `{header['judge']}`) | {faith_cell} |",
        f"| Refusal Accuracy | {refusal_cell} |",
        f"| Tool Call Correct | {tool_cell} |",
        (
            f"| Latency trung bình / p50 / p95 | {lat_cell} | "
            f"Tổng lượt gọi: `{summary['total_items']}` |"
        ),
        f"| Token tổng (in / out / thinking) | {tok_cell} | Từ metadata của generator |",
        "",
        "## Chi tiết theo nhóm câu hỏi (`category`)",
        "",
        "| Nhóm | Số câu | Recall@k | MRR | Từ chối thực tế | Faithfulness |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cat, stats in sorted(summary["by_category"].items()):
        rec_s = f"{stats['recall'] * 100:.1f}%" if stats["recall"] is not None else "–"
        mrr_s = f"{stats['mrr']:.3f}" if stats["mrr"] is not None else "–"
        faith_s = (
            f"{stats['faithfulness'] * 100:.1f}%"
            if stats["faithfulness"] is not None
            else "–"
        )
        lines.append(
            f"| `{cat}` | {stats['count']} | {rec_s} | {mrr_s} | {stats['refused']} | {faith_s} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_score_stage(
    answers_path: Path,
    out_path: Path,
    *,
    judge_backend: str,
    cache_path: Path | None = None,
    max_rpm: int | None = None,
    limit: int | None = None,
    chunk_max_tokens: int = 500,
    rerank_model: str = "none",
    judge_llm: LLMClient | None = None,
    settings: Settings | None = None,
    scored_items_out: Path | None = None,
) -> dict[str, Any]:
    """Score generated answers using a cross-model judge without calling retrieval or generator."""
    selected_judge = judge_backend.strip().lower()
    if selected_judge not in ("gemini", "ollama"):
        raise ValueError(f"judge backend không hợp lệ: {judge_backend!r}")

    rows = _load_jsonl(answers_path)
    if limit is not None:
        rows = rows[:limit]
    if not rows:
        raise ValueError(f"Không có câu trả lời nào trong {answers_path}")

    generator_names: list[str] = []
    for row in rows:
        gen_name = str(row.get("generator") or "")
        gen_backend = _detect_backend(gen_name, row.get("generator_backend"))
        if gen_backend == selected_judge:
            raise ValueError(
                f"Yêu cầu chấm chéo: --judge ({selected_judge!r}) phải khác "
                f"backend sinh ({gen_backend!r}) của generator {gen_name!r}."
            )
        if gen_name:
            generator_names.append(gen_name)

    cfg = settings or Settings()

    with ExitStack() as stack:
        base_judge = judge_llm
        if base_judge is None:
            if selected_judge == "ollama":
                base_judge = OllamaClient(
                    base_url=cfg.ollama_url,
                    model=cfg.ollama_model,
                    timeout=300.0,
                    keep_alive="10m",
                    options={"num_predict": 48, "temperature": 0.0, "num_ctx": 4096},
                )
            else:
                base_judge = make_client(cfg, backend="gemini")
            close_fn = getattr(base_judge, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)

        active_judge: LLMClient
        if cache_path is not None:
            active_judge = stack.enter_context(CachingLLM(base_judge, cache_path, max_rpm=max_rpm))
        else:
            active_judge = base_judge

        eval_retrieval_items: list[dict[str, Any]] = []
        refusal_pairs: list[tuple[bool, bool]] = []
        tool_results: list[bool] = []
        faithful_flags: list[bool] = []
        judge_errors = 0
        latencies: list[float] = []
        input_tokens = 0
        output_tokens = 0
        thinking_tokens = 0
        by_cat: dict[str, dict[str, Any]] = {}
        scored_rows: list[dict[str, Any]] = []

        first_row = rows[0]
        top_k = int(first_row.get("top_k", 5))

        for row in rows:
            cat = str(row.get("category", "policy"))
            cat_bucket = by_cat.setdefault(
                cat,
                {
                    "count": 0,
                    "refused": 0,
                    "recalls": [],
                    "mrrs": [],
                    "faithful": [],
                },
            )
            cat_bucket["count"] += 1

            retrieved_chunks = [
                rc.chunk for rc in _deserialize_retrieved_chunks(row.get("retrieved_chunks") or [])
            ]
            gold_refs = row.get("gold_refs") or []
            should_refuse = bool(row.get("should_refuse", False))
            did_refuse = bool(row.get("refused", False))
            if did_refuse:
                cat_bucket["refused"] += 1

            eligible = is_retrieval_eligible(
                {
                    "category": cat,
                    "should_refuse": should_refuse,
                    "gold_refs": gold_refs,
                }
            )
            eval_retrieval_items.append(
                {
                    "id": row["id"],
                    "category": cat,
                    "should_refuse": should_refuse,
                    "gold_refs": gold_refs,
                    "retrieved": retrieved_chunks,
                }
            )
            if eligible:
                cat_bucket["recalls"].append(recall_at_k(retrieved_chunks, gold_refs, top_k))
                cat_bucket["mrrs"].append(reciprocal_rank(retrieved_chunks, gold_refs))

            refusal_pairs.append((should_refuse, did_refuse))

            expected_tool = row.get("expected_tool")
            if cat == "calc" or expected_tool is not None:
                raw_tcs = row.get("tool_calls") or []
                tcs = [
                    ToolCall(name=str(tc["name"]), arguments=dict(tc.get("arguments") or {}))
                    for tc in raw_tcs
                ]
                exp_val_raw = row.get("expected_value")
                exp_val = float(exp_val_raw) if exp_val_raw is not None else None
                tool_results.append(
                    tool_call_correct(expected_tool, exp_val, tcs, str(row.get("answer", "")))
                )

            item_faithful: bool | None = None
            if not did_refuse:
                contexts = [str(c) for c in (row.get("contexts") or [])]
                try:
                    item_faithful = judge_faithfulness(
                        str(row.get("answer", "")),
                        contexts,
                        active_judge,
                    )
                    faithful_flags.append(item_faithful)
                    cat_bucket["faithful"].append(item_faithful)
                except ValueError:
                    judge_errors += 1

            lat = row.get("latency_s")
            if isinstance(lat, (int, float)) and not isinstance(lat, bool) and math.isfinite(lat):
                latencies.append(float(lat))
            for key, acc_name in (
                ("input_tokens", "in"),
                ("output_tokens", "out"),
                ("thinking_tokens", "think"),
            ):
                val = row.get(key)
                if isinstance(val, int) and not isinstance(val, bool):
                    if acc_name == "in":
                        input_tokens += val
                    elif acc_name == "out":
                        output_tokens += val
                    else:
                        thinking_tokens += val

            scored_rows.append(
                {
                    "id": row["id"],
                    "category": cat,
                    "should_refuse": should_refuse,
                    "refused": did_refuse,
                    "recall_at_k": (
                        recall_at_k(retrieved_chunks, gold_refs, top_k) if eligible else None
                    ),
                    "mrr": reciprocal_rank(retrieved_chunks, gold_refs) if eligible else None,
                    "faithful": item_faithful,
                    "question": row.get("question", ""),
                    "answer": row.get("answer", ""),
                    "contexts": row.get("contexts") or [],
                    "gold_refs": gold_refs,
                }
            )

        retrieval_summary = evaluate_retrieval(eval_retrieval_items, k=top_k)
        by_category_formatted: dict[str, dict[str, Any]] = {}
        for cat, bucket in by_cat.items():
            recalls = bucket["recalls"]
            mrrs = bucket["mrrs"]
            faiths = bucket["faithful"]
            by_category_formatted[cat] = {
                "count": bucket["count"],
                "refused": bucket["refused"],
                "recall": (sum(recalls) / len(recalls)) if recalls else None,
                "mrr": (sum(mrrs) / len(mrrs)) if mrrs else None,
                "faithfulness": (sum(1 for x in faiths if x) / len(faiths)) if faiths else None,
            }

        expected_refusals = sum(1 for exp, _ in refusal_pairs if exp)
        true_refusals = sum(1 for exp, act in refusal_pairs if exp and act)
        false_refusals = sum(1 for exp, act in refusal_pairs if (not exp) and act)
        total_refusals = sum(1 for _, act in refusal_pairs if act)
        gen_counter = Counter(generator_names)
        generator_label = gen_counter.most_common(1)[0][0] if gen_counter else "unknown"
        summary = {
            "total_items": len(rows),
            "top_k": top_k,
            "retrieval_eligible": retrieval_summary["eligible_count"],
            "retrieval_ignored": retrieval_summary["ignored_count"],
            "recall_at_5": retrieval_summary["recall_at_k"],
            "mrr": retrieval_summary["mrr"],
            "faithfulness": (
                (sum(1 for x in faithful_flags if x) / len(faithful_flags))
                if faithful_flags
                else None
            ),
            "faithful_count": sum(1 for x in faithful_flags if x),
            "judged_count": len(faithful_flags),
            "judge_errors": judge_errors,
            "refusal_accuracy": refusal_accuracy(refusal_pairs),
            "expected_refusals": expected_refusals,
            "true_refusals": true_refusals,
            "false_refusals": false_refusals,
            "actual_refusals": total_refusals,
            "tool_call_correct": (
                (sum(1 for x in tool_results if x) / len(tool_results)) if tool_results else None
            ),
            "calc_count": len(tool_results),
            "latency_avg_s": (sum(latencies) / len(latencies)) if latencies else None,
            "latency_p50_s": _percentile(latencies, 0.50),
            "latency_p95_s": _percentile(latencies, 0.95),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "thinking_tokens": thinking_tokens,
            "by_category": by_category_formatted,
        }
        header = {
            "git_sha": _git_short_sha(),
            "split": str(first_row.get("split", "dev")),
            "embed_model": str(first_row.get("embed_model", cfg.embed_model)),
            "rerank_model": rerank_model,
            "generator": generator_label,
            "judge": active_judge.model_id,
            "max_tokens": chunk_max_tokens,
            "top_k": top_k,
            "rerank_candidates": int(first_row.get("rerank_candidates", cfg.rerank_candidates)),
            "min_score": float(first_row.get("min_score", cfg.min_score)),
        }

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(format_eval_report(summary, header), encoding="utf-8")

        if scored_items_out is not None:
            scored_items_out.parent.mkdir(parents=True, exist_ok=True)
            with scored_items_out.open("w", encoding="utf-8", newline="\n") as handle:
                for item in scored_rows:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")

        return summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="3-stage RAG evaluation runner")
    parser.add_argument("--stage", choices=("retrieve", "generate", "score"), required=True)
    parser.add_argument("--goldset", type=Path, default=Path("eval/goldset.jsonl"))
    parser.add_argument("--split", choices=("dev", "test", "beta"), default="dev")
    parser.add_argument("--allow-test-split", action="store_true")
    parser.add_argument("--contexts", type=Path, default=Path("eval/contexts.jsonl"))
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--backend", choices=("gemini", "ollama"), default="gemini")
    parser.add_argument("--judge", choices=("gemini", "ollama"))
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--max-rpm", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-score", type=float)
    parser.add_argument("--chunk-max-tokens", type=int, default=500)
    parser.add_argument("--rerank-model", default="none")
    parser.add_argument("--scored-items-out", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.stage == "retrieve":
        run_retrieve_stage(
            args.goldset,
            args.out,
            split=args.split,
            top_k=args.top_k,
            limit=args.limit,
            allow_test_split=args.allow_test_split,
        )
        return 0
    if args.stage == "generate":
        cache = args.cache or Path(f"eval/cache_generate_{args.backend}.jsonl")
        run_generate_stage(
            args.contexts,
            args.out,
            backend=args.backend,
            cache_path=cache,
            max_rpm=args.max_rpm,
            limit=args.limit,
            min_score=args.min_score,
            top_k=args.top_k,
        )
        return 0
    if args.stage == "score":
        if args.answers is None or args.judge is None:
            raise ValueError("--stage score yêu cầu cả --answers và --judge.")
        cache = args.cache or Path(f"eval/cache_judge_{args.judge}.jsonl")
        summary = run_score_stage(
            args.answers,
            args.out,
            judge_backend=args.judge,
            cache_path=cache,
            max_rpm=args.max_rpm,
            limit=args.limit,
            chunk_max_tokens=args.chunk_max_tokens,
            rerank_model=args.rerank_model,
            scored_items_out=args.scored_items_out,
        )
        faith_str = (
            f"{summary['faithfulness']:.4f}"
            if summary["faithfulness"] is not None
            else "N/A"
        )
        print(
            f"[score] items={summary['total_items']} "
            f"Recall@{summary['top_k']}={summary['recall_at_5']:.4f} "
            f"MRR={summary['mrr']:.4f} Faithfulness={faith_str} "
            f"RefusalAcc={summary['refusal_accuracy']:.4f}"
        )
        return 0
    raise ValueError(f"stage không hợp lệ: {args.stage!r}")


if __name__ == "__main__":
    raise SystemExit(main())
