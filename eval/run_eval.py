import argparse
import hashlib
import json
import math
import subprocess
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from ctut_rag.config import Settings
from ctut_rag.generation.guardrails import classify_intent, is_prompt_injection
from ctut_rag.generation.pipeline import DenseRetriever, RagPipeline, Reranker, Retriever
from ctut_rag.generation.prompts import _normalize_history, format_chunk_block
from ctut_rag.generation.rewrite import expand_abbreviations, load_abbreviations, rewrite_query
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import (
    LLMClient,
    LLMError,
    LLMResponse,
    Message,
    ToolCall,
    ToolSpec,
    make_client,
)
from ctut_rag.llm.ollama import OllamaClient
from ctut_rag.llm.openai_compat import OpenAICompatibleClient
from ctut_rag.retrieval._serde import chunk_to_record, record_to_chunk
from ctut_rag.retrieval.bm25 import Bm25Index
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.hybrid import DEFAULT_YEAR_MISMATCH_WEIGHT, HybridRetriever
from ctut_rag.retrieval.index_io import (
    compute_file_sha256,
    load_chunks,
    load_index_meta,
    restore_index,
)
from ctut_rag.retrieval.reranker import (
    DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC,
    DEFAULT_RERANK_SUPERSEDED_ORDERING,
    DEFAULT_RERANK_TIER_ORDERING,
    DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
    CrossEncoderReranker,
)
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore
from ctut_rag.tools.rules import GradingRules, load_rules
from eval._io import load_jsonl as _load_jsonl
from eval.cache import CachingLLM
from eval.judge import judge_answer_row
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
_VALID_BACKENDS = ("gemini", "ollama", "openai_compat")
RANKING_PROFILES = ("raw_rrf", "tier_l1", "tier_l1_l2", "tier_l1_l2_year")
_DEFAULT_CHUNK_MAX_TOKENS = 300
_MAX_HYBRID_RRF_SCORE = 2.0 / 61.0


def _normalize_rerank_label(value: str | None) -> str:
    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned or cleaned.lower() == "none":
        return "none"
    return cleaned


def _abbreviations_hash(mapping: Mapping[str, str]) -> str:
    if not mapping:
        return "none"
    canonical = sorted((k.strip().casefold(), v.strip()) for k, v in mapping.items() if k.strip())
    if not canonical:
        return "none"
    payload = json.dumps(canonical, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:12]


def _resolve_row_bool(row: Mapping[str, Any], key: str, default: bool) -> bool:
    value = row.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"{key} không hợp lệ ở dòng {row.get('id')}: {value!r}")
    return value


def _parse_history_messages(raw_history: Any) -> list[Message]:
    return [
        Message(role=m["role"], content=m["content"])
        for m in (raw_history or [])
        if isinstance(m, Mapping)
        and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
    ]


def _validate_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} phải là số nguyên >= 1.")
    return value


def _validate_optional_limit(limit: Any) -> int | None:
    if limit is None:
        return None
    return _validate_positive_int(limit, "limit")


def _resolve_row_str(row: Mapping[str, Any], key: str, default: str) -> str:
    value = row.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} không hợp lệ ở dòng {row.get('id')}: {value!r}")
    return value.strip()


def _resolve_required_row_str(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} không hợp lệ ở dòng {row.get('id')}: {value!r}")
    return value.strip()


def _resolve_optional_str(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} không hợp lệ ở dòng {row.get('id')}: {value!r}")
    return value.strip()


def _resolve_row_positive_int(row: Mapping[str, Any], key: str, default: int) -> int:
    value = row.get(key)
    if value is None:
        return default
    return _validate_positive_int(value, key)


def _resolve_row_float(row: Mapping[str, Any], key: str, default: float) -> float:
    value = row.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{key} không hợp lệ ở dòng {row.get('id')}: {value!r}")
    return float(value)


def _ensure_no_test_split(rows: Sequence[Mapping[str, Any]], allow_test_split: bool) -> None:
    if allow_test_split:
        return
    if any(row.get("split") == "test" for row in rows):
        raise ValueError(
            "Không được phép chạy trên split='test' trước Task 17 "
            "(trừ khi truyền --allow-test-split)."
        )


def _sum_optional_ints(values: Sequence[int | None]) -> int | None:
    non_null = [v for v in values if isinstance(v, int) and not isinstance(v, bool)]
    if not non_null:
        return None
    return sum(non_null)


def _git_short_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip() or "unknown"
    except Exception:
        return "unknown"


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
        raw_history = item.get("history")
        if not isinstance(raw_history, list):
            errors.append(f"Item {item_id}: history phải là list")
        else:
            for h_idx, h_msg in enumerate(raw_history, start=1):
                if (
                    not isinstance(h_msg, Mapping)
                    or h_msg.get("role") not in ("user", "assistant")
                    or not isinstance(h_msg.get("content"), str)
                ):
                    errors.append(
                        f"Item {item_id} history #{h_idx}: phải có role "
                        "('user'/'assistant') và content str"
                    )
        if not isinstance(item.get("answer"), str):
            errors.append(f"Item {item_id}: answer phải là str")
        expected_tool = item.get("expected_tool")
        if expected_tool is not None and (
            not isinstance(expected_tool, str) or not expected_tool.strip()
        ):
            errors.append(f"Item {item_id}: expected_tool={expected_tool!r} không hợp lệ")
        expected_value = item.get("expected_value")
        if expected_value is not None and (
            isinstance(expected_value, bool)
            or not isinstance(expected_value, (int, float))
            or not math.isfinite(expected_value)
        ):
            errors.append(f"Item {item_id}: expected_value={expected_value!r} không hợp lệ")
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
            has_quote = isinstance(quote, str) and bool(quote.strip())
            if article is not None and not has_article:
                errors.append(
                    f"Item {item_id} ref #{ref_idx}: article phải là str khác rỗng hoặc null"
                )
            if quote is not None and not has_quote:
                errors.append(
                    f"Item {item_id} ref #{ref_idx}: quote phải là str khác rỗng hoặc null"
                )
            has_long_quote = has_quote and len(str(quote).split()) >= 8
            if not (has_article or has_long_quote):
                errors.append(
                    f"Item {item_id} ref #{ref_idx}: phải có article hoặc quote >= 8 từ"
                )
            if chunks_by_doc is not None:
                doc_chunks = chunks_by_doc.get(doc_id, [])
                if has_article and not any(
                    ch.article and normalize_text(str(article)) == normalize_text(ch.article)
                    for ch in doc_chunks
                ):
                    errors.append(
                        f"Item {item_id} ref #{ref_idx}: article={article!r} "
                        f"không tồn tại trong doc_id={doc_id!r}"
                    )
                if has_quote and not any(
                    normalize_text(str(quote)) in normalize_text(ch.text) for ch in doc_chunks
                ):
                    errors.append(
                        f"Item {item_id} ref #{ref_idx}: quote không khớp chunk nào "
                        f"của doc_id={doc_id!r}"
                    )
                if not any(ref_matches_chunk(ref, ch) for ch in doc_chunks):
                    errors.append(
                        f"Item {item_id} ref #{ref_idx}: không khớp chunk nào của doc_id={doc_id!r}"
                    )

    for item in items:
        item_id = item.get("id")
        variant_of = item.get("variant_of")
        if variant_of is not None:
            if (
                not isinstance(variant_of, str)
                or not variant_of.strip()
                or variant_of not in seen_ids
                or variant_of == item_id
            ):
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
    if lower.startswith("openai_compat/"):
        return "openai_compat"
    if lower.startswith("gemini/") or lower.startswith("gemini-"):
        return "gemini"
    if lower.startswith("ollama/") or "qwen" in lower:
        return "ollama"
    raise ValueError(f"Không xác định được backend sinh từ generator={generator!r}.")


def _expected_model_id(backend: str, cfg: Settings) -> str:
    if backend == "ollama":
        return f"ollama/{cfg.ollama_model.strip()}"
    if backend == "openai_compat":
        model = (
            cfg.openai_compat_model.strip()
            if isinstance(cfg.openai_compat_model, str)
            else ""
        )
        if not model:
            raise LLMError(
                "Thiếu OPENAI_COMPAT_MODEL trong cấu hình để xác định model OpenAI-compatible."
            )
        return f"openai_compat/{model}"
    if backend == "gemini":
        return f"gemini/{cfg.gemini_model.strip().removeprefix('models/')}"
    raise ValueError(f"backend không hợp lệ: {backend!r}")


def _base_model_name(model_id: str) -> str:
    cleaned = model_id.strip().lower()
    for prefix in _VALID_BACKENDS:
        tag = f"{prefix}/"
        if cleaned.startswith(tag):
            cleaned = cleaned[len(tag) :].strip()
            break
    return cleaned.removeprefix("models/").strip()


def _model_family(model_id: str) -> str | None:
    base = _base_model_name(model_id)
    if "qwen" in base:
        return "qwen"
    if "gemini" in base:
        return "gemini"
    return None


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
    """Thin LLMClient decorator accumulating tokens/latency/tool_calls across calls."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.responses: list[LLMResponse] = []

    @property
    def last_response(self) -> LLMResponse | None:
        return self.responses[-1] if self.responses else None

    @property
    def model_id(self) -> str:
        return self.inner.model_id

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        resp = self.inner.generate(messages, tools=tools)
        self.responses.append(resp)
        return resp

    def stream(self, messages: list[Message]) -> Any:
        return self.inner.stream(messages)


class _LazyJudgeClient:
    """Defer judge HTTP client instantiation until the first uncached generate() call."""

    def __init__(self, backend: str, cfg: Settings) -> None:
        self._backend = backend
        self._cfg = cfg
        self._inner: LLMClient | None = None
        if self._backend == "openai_compat":
            _expected_model_id(self._backend, self._cfg)

    @property
    def model_id(self) -> str:
        return _expected_model_id(self._backend, self._cfg)

    @property
    def cache_params(self) -> dict[str, int | float] | None:
        if self._backend == "openai_compat":
            return {"temperature": 0.0, "max_tokens": 64}
        if self._backend == "gemini":
            return {"temperature": 0.0}
        return None

    def _get_inner(self) -> LLMClient:
        if self._inner is None:
            if self._backend == "ollama":
                self._inner = OllamaClient(
                    base_url=self._cfg.ollama_url,
                    model=self._cfg.ollama_model,
                    timeout=300.0,
                    keep_alive="10m",
                    options={"num_predict": 48, "temperature": 0.0, "num_ctx": 8192},
                )
            elif self._backend == "openai_compat":
                base_url = (
                    self._cfg.openai_compat_url.strip()
                    if isinstance(self._cfg.openai_compat_url, str)
                    else ""
                )
                if not base_url:
                    raise LLMError(
                        "Thiếu OPENAI_COMPAT_URL trong cấu hình để khởi tạo "
                        "OpenAICompatibleClient."
                    )
                model = _expected_model_id("openai_compat", self._cfg).removeprefix(
                    "openai_compat/"
                )
                self._inner = OpenAICompatibleClient(
                    base_url=base_url,
                    model=model,
                    api_key=self._cfg.openai_compat_api_key,
                    timeout=self._cfg.openai_compat_timeout,
                    temperature=0.0,
                    max_tokens=64,
                )
            else:
                self._inner = make_client(
                    self._cfg.model_copy(update={"gemini_temperature": 0.0}),
                    backend="gemini",
                )
        return self._inner

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        return self._get_inner().generate(messages, tools=tools)

    def stream(self, messages: list[Message]) -> Iterator[str]:
        return self._get_inner().stream(messages)

    def close(self) -> None:
        if self._inner is not None:
            close_fn = getattr(self._inner, "close", None)
            if callable(close_fn):
                close_fn()
            self._inner = None


def run_retrieve_stage(
    goldset_path: Path,
    out_path: Path,
    *,
    split: str = "dev",
    top_k: int = 5,
    limit: int | None = None,
    allow_test_split: bool = False,
    category: str | None = None,
    retriever_mode: str = "dense",
    ranking_profile: str = "tier_l1_l2_year",
    index_dir: Path | None = None,
    rerank_model: str | None = None,
    rerank_candidates: int | None = None,
    enable_rewrite: bool = False,
    rewrite_backend: str = "gemini",
    rewrite_cache_path: Path | None = None,
    rewrite_max_rpm: int | None = None,
    abbreviations: Mapping[str, str] | None = None,
    abbreviations_path: Path | None = None,
    rewrite_llm: LLMClient | None = None,
    retriever: Retriever | None = None,
    reranker: Reranker | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run retrieval stage only (optional rewrite LLM for multi-turn), write ``contexts.jsonl``."""
    if split not in _VALID_SPLITS:
        raise ValueError(f"split không hợp lệ: {split!r}")
    if split == "test" and not allow_test_split:
        raise ValueError(
            "Không được phép chạy --split test trước Task 17 (trừ khi truyền --allow-test-split)."
        )
    selected_category: str | None = None
    if category is not None:
        cleaned_cat = category.strip()
        if cleaned_cat not in _VALID_CATEGORIES:
            raise ValueError(f"category không hợp lệ: {category!r}")
        selected_category = cleaned_cat
    selected_mode = retriever_mode.strip().lower()
    if selected_mode not in ("dense", "hybrid"):
        raise ValueError(f"retriever_mode không hợp lệ: {retriever_mode!r}")
    selected_ranking_profile = ranking_profile.strip().lower()
    if selected_ranking_profile not in RANKING_PROFILES:
        raise ValueError(f"ranking_profile không hợp lệ: {ranking_profile!r}")
    ranking_profile_label = selected_ranking_profile if selected_mode == "hybrid" else "none"
    selected_rw_backend = rewrite_backend.strip().lower()
    if selected_rw_backend not in _VALID_BACKENDS:
        raise ValueError(f"rewrite_backend không hợp lệ: {rewrite_backend!r}")
    top_k = _validate_positive_int(top_k, "top_k")
    validated_limit = _validate_optional_limit(limit)

    cfg = settings or Settings()
    active_index_dir = index_dir or cfg.index_dir
    active_qdrant_url = (
        str(active_index_dir / "qdrant") if index_dir is not None else cfg.qdrant_url
    )
    effective_rerank_cands = (
        _validate_positive_int(rerank_candidates, "rerank_candidates")
        if rerank_candidates is not None
        else cfg.rerank_candidates
    )
    cleaned_rerank = _normalize_rerank_label(rerank_model)
    if cleaned_rerank == "none":
        cleaned_rerank = ""
    if not cleaned_rerank and reranker is not None:
        cleaned_rerank = str(getattr(reranker, "model_name", "custom")).strip()
    rerank_label = _normalize_rerank_label(cleaned_rerank)

    active_abbreviations: dict[str, str]
    if abbreviations is not None:
        active_abbreviations = dict(abbreviations)
    elif abbreviations_path is not None:
        active_abbreviations = load_abbreviations(abbreviations_path)
    elif enable_rewrite:
        active_abbreviations = load_abbreviations()
    else:
        active_abbreviations = {}

    chunks_path = active_index_dir / "chunks.jsonl"
    index_chunks_sha256 = compute_file_sha256(chunks_path) if chunks_path.is_file() else None
    index_meta = load_index_meta(active_index_dir)
    raw_meta_tokens = index_meta.get("max_tokens") if isinstance(index_meta, Mapping) else None
    meta_chunk_tokens = (
        _validate_positive_int(raw_meta_tokens, "max_tokens")
        if raw_meta_tokens is not None
        else None
    )

    abbr_hash = _abbreviations_hash(active_abbreviations)
    rw_backend_label = selected_rw_backend if enable_rewrite else "none"

    gold_items = [row for row in _load_jsonl(goldset_path) if row.get("split") == split]
    if selected_category is not None:
        gold_items = [row for row in gold_items if row.get("category") == selected_category]
    if validated_limit is not None:
        gold_items = gold_items[:validated_limit]

    existing_by_id: dict[str, dict[str, Any]] = {}
    if out_path.is_file():
        existing_chunk_tokens: set[int] = set()
        for row in _load_jsonl(out_path):
            row_split = row.get("split")
            if row_split is not None and row_split != split:
                raise ValueError(
                    f"Không thể resume {out_path}: cấu hình split hiện có "
                    f"({row_split!r}) khác {split!r}."
                )
            if selected_category is not None:
                row_cat = row.get("category")
                if row_cat is not None and str(row_cat) != selected_category:
                    raise ValueError(
                        f"Không thể resume {out_path}: category hiện có "
                        f"({row_cat!r}) khác {selected_category!r}."
                    )
            row_top_k = row.get("top_k")
            if row_top_k is not None and row_top_k != top_k:
                raise ValueError(
                    f"Không thể resume {out_path}: cấu hình top_k hiện có "
                    f"({row_top_k!r}) khác {top_k!r}."
                )
            row_embed = row.get("embed_model")
            if row_embed is not None and str(row_embed) != cfg.embed_model:
                raise ValueError(
                    f"Không thể resume {out_path}: embed_model hiện có "
                    f"({row_embed!r}) khác {cfg.embed_model!r}."
                )
            row_rc = row.get("rerank_candidates")
            if (
                row_rc is not None
                and _validate_positive_int(row_rc, "rerank_candidates") != effective_rerank_cands
            ):
                raise ValueError(
                    f"Không thể resume {out_path}: rerank_candidates hiện có "
                    f"({row_rc!r}) khác {effective_rerank_cands!r}."
                )
            row_mode = _resolve_row_str(row, "retriever_mode", "dense")
            if row_mode != selected_mode:
                raise ValueError(
                    f"Không thể resume {out_path}: retriever_mode hiện có "
                    f"({row_mode!r}) khác {selected_mode!r}."
                )
            if "ranking_profile" in row:
                row_rp = _resolve_required_row_str(row, "ranking_profile")
                if row_rp != ranking_profile_label:
                    raise ValueError(
                        f"Không thể resume {out_path}: ranking_profile hiện có "
                        f"({row_rp!r}) khác {ranking_profile_label!r}."
                    )
            if "index_chunks_sha256" in row:
                row_sha = _resolve_optional_str(row, "index_chunks_sha256")
                if row_sha != index_chunks_sha256:
                    raise ValueError(
                        f"Không thể resume {out_path}: index_chunks_sha256 hiện có "
                        f"({row_sha!r}) khác {index_chunks_sha256!r}."
                    )
            row_rm = _normalize_rerank_label(_resolve_row_str(row, "rerank_model", "none"))
            if row_rm != rerank_label:
                raise ValueError(
                    f"Không thể resume {out_path}: rerank_model hiện có "
                    f"({row_rm!r}) khác {rerank_label!r}."
                )
            row_chunk_tokens = row.get("chunk_max_tokens")
            if row_chunk_tokens is not None:
                ct_val = _validate_positive_int(row_chunk_tokens, "chunk_max_tokens")
                if meta_chunk_tokens is not None and ct_val != meta_chunk_tokens:
                    raise ValueError(
                        f"Không thể resume {out_path}: chunk_max_tokens hiện có "
                        f"({ct_val!r}) khác {meta_chunk_tokens!r}."
                    )
                existing_chunk_tokens.add(ct_val)
            row_rw_enabled = _resolve_row_bool(row, "rewrite_enabled", False)
            if row_rw_enabled != bool(enable_rewrite):
                raise ValueError(
                    f"Không thể resume {out_path}: rewrite_enabled hiện có "
                    f"({row_rw_enabled!r}) khác {bool(enable_rewrite)!r}."
                )
            row_rw_backend = _resolve_row_str(row, "rewrite_backend", "none")
            if row_rw_backend != rw_backend_label:
                raise ValueError(
                    f"Không thể resume {out_path}: rewrite_backend hiện có "
                    f"({row_rw_backend!r}) khác {rw_backend_label!r}."
                )
            row_abbr_hash = _resolve_row_str(row, "abbreviations_hash", "none")
            if row_abbr_hash != abbr_hash:
                raise ValueError(
                    f"Không thể resume {out_path}: abbreviations_hash hiện có "
                    f"({row_abbr_hash!r}) khác {abbr_hash!r}."
                )
            rid = row.get("id")
            if isinstance(rid, str):
                existing_by_id[rid] = row
        if len(existing_chunk_tokens) > 1:
            raise ValueError(
                f"Không thể resume {out_path}: trộn chunk_max_tokens "
                f"({sorted(existing_chunk_tokens)})."
            )

    pending = [item for item in gold_items if str(item["id"]) not in existing_by_id]

    if pending:
        with ExitStack() as stack:
            active_retriever = retriever
            if active_retriever is None:
                embedder = stack.enter_context(
                    Embedder(
                        model_name=cfg.embed_model,
                        cache_dir=active_index_dir / "embed_cache",
                        torch_threads=cfg.torch_threads,
                    )
                )
                store = stack.enter_context(VectorStore(active_qdrant_url))
                if chunks_path.is_file():
                    restore_index(store, active_index_dir, embedder)
                dense = DenseRetriever(embedder=embedder, store=store)
                if selected_mode == "hybrid":
                    bm25 = Bm25Index(
                        load_chunks(active_index_dir),
                        cache_path=active_index_dir / "bm25_tokens.json",
                    )
                    if selected_ranking_profile == "raw_rrf":
                        active_retriever = HybridRetriever(
                            dense=dense,
                            bm25=bm25,
                            min_pool_k=0,
                            candidate_multiplier=2,
                            tier_weights=None,
                            superseded_weight=1.0,
                            max_report_chunks=None,
                            max_chunks_per_doc=None,
                        )
                    elif selected_ranking_profile == "tier_l1_l2_year":
                        active_retriever = HybridRetriever(
                            dense=dense,
                            bm25=bm25,
                            enable_year_boost=True,
                            year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT,
                        )
                    else:
                        active_retriever = HybridRetriever(dense=dense, bm25=bm25)
                else:
                    active_retriever = dense

            active_reranker = reranker
            if active_reranker is None and cleaned_rerank:
                reranker_kwargs: dict[str, Any] = {
                    "model_name": cleaned_rerank,
                    "torch_threads": cfg.torch_threads,
                }
                if selected_mode == "hybrid" and selected_ranking_profile in (
                    "tier_l1_l2",
                    "tier_l1_l2_year",
                ):
                    reranker_kwargs["tier_ordering_weights"] = DEFAULT_RERANK_TIER_ORDERING
                    reranker_kwargs["superseded_ordering_weight"] = (
                        DEFAULT_RERANK_SUPERSEDED_ORDERING
                    )
                    if selected_ranking_profile == "tier_l1_l2_year":
                        reranker_kwargs["enable_year_aware_ordering"] = True
                        reranker_kwargs["year_mismatch_ordering_weight"] = (
                            DEFAULT_RERANK_YEAR_MISMATCH_ORDERING
                        )
                        reranker_kwargs["max_handbook_chunks_per_doc"] = (
                            DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC
                        )
                active_reranker = stack.enter_context(CrossEncoderReranker(**reranker_kwargs))

            active_rewrite_llm: LLMClient | None = None
            has_pending_history = any(
                bool(_normalize_history(_parse_history_messages(item.get("history"))))
                for item in pending
            )
            if enable_rewrite and has_pending_history:
                base_rw = rewrite_llm
                if base_rw is None:
                    base_rw = make_client(cfg, backend=selected_rw_backend)
                    close_fn = getattr(base_rw, "close", None)
                    if callable(close_fn):
                        stack.callback(close_fn)
                if rewrite_cache_path is not None:
                    active_rewrite_llm = stack.enter_context(
                        CachingLLM(
                            base_rw,
                            rewrite_cache_path,
                            max_rpm=rewrite_max_rpm,
                            owns_inner=False,
                        )
                    )
                else:
                    active_rewrite_llm = base_rw

            fetch_k = max(effective_rerank_cands, top_k) if active_reranker is not None else top_k
            for item in pending:
                cohort_raw = item.get("cohort")
                cohort = (
                    cohort_raw
                    if isinstance(cohort_raw, int) and not isinstance(cohort_raw, bool)
                    else None
                )
                raw_question = str(item["question"])
                expanded = (
                    expand_abbreviations(raw_question, active_abbreviations)
                    if active_abbreviations
                    else raw_question
                )
                retrieval_query = expanded
                if enable_rewrite and active_rewrite_llm is not None:
                    item_history = _parse_history_messages(item.get("history"))
                    if _normalize_history(item_history):
                        rewritten = rewrite_query(
                            expanded,
                            item_history,
                            active_rewrite_llm,
                        )
                        if active_abbreviations and rewritten != expanded:
                            retrieval_query = expand_abbreviations(
                                rewritten, active_abbreviations
                            )
                        else:
                            retrieval_query = rewritten

                retrieved = active_retriever.retrieve(
                    retrieval_query, k=fetch_k, cohort=cohort
                )
                if active_reranker is not None:
                    retrieved = active_reranker.rerank(
                        retrieval_query, retrieved, top_n=top_k
                    )
                else:
                    retrieved = list(retrieved[:top_k])
                record = {
                    "id": item["id"],
                    "split": item["split"],
                    "category": item["category"],
                    "question": item["question"],
                    "rewritten_query": retrieval_query,
                    "rewrite_enabled": bool(enable_rewrite),
                    "rewrite_backend": rw_backend_label,
                    "abbreviations_hash": abbr_hash,
                    "history": item.get("history") or [],
                    "gold_answer": item.get("answer", ""),
                    "gold_refs": item.get("gold_refs") or [],
                    "should_refuse": bool(item.get("should_refuse", False)),
                    "expected_tool": item.get("expected_tool"),
                    "expected_value": item.get("expected_value"),
                    "variant_of": item.get("variant_of"),
                    "cohort": cohort,
                    "embed_model": cfg.embed_model,
                    "retriever_mode": selected_mode,
                    "ranking_profile": ranking_profile_label,
                    "index_chunks_sha256": index_chunks_sha256,
                    "rerank_model": rerank_label,
                    "chunk_max_tokens": meta_chunk_tokens,
                    "top_k": top_k,
                    "rerank_candidates": effective_rerank_cands,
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
    summary: dict[str, Any] = {
        "split": split,
        "top_k": top_k,
        "total_items": len(gold_items),
        "newly_retrieved": len(pending),
        "recall_at_k": metrics["recall_at_k"],
        "mrr": metrics["mrr"],
        "eligible_count": metrics["eligible_count"],
        "ignored_count": metrics["ignored_count"],
    }
    if top_k == 5:
        summary["recall_at_5"] = metrics["recall_at_k"]
    print(
        f"[retrieve] split={split} total={summary['total_items']} "
        f"eligible={summary['eligible_count']} ignored={summary['ignored_count']} "
        f"Recall@{top_k}={summary['recall_at_k']:.4f} MRR={summary['mrr']:.4f}"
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
    category: str | None = None,
    min_score: float | None = None,
    top_k: int = 5,
    enable_tools: bool = False,
    rules: GradingRules | None = None,
    rules_path: Path | None = None,
    allow_test_split: bool = False,
    llm: LLMClient | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run generation stage on precomputed contexts with JSONL resume & LLM cache."""
    selected_backend = backend.strip().lower()
    if selected_backend not in _VALID_BACKENDS:
        raise ValueError(f"backend không hợp lệ: {backend!r}")
    selected_category: str | None = None
    if category is not None:
        cleaned_cat = category.strip()
        if cleaned_cat not in _VALID_CATEGORIES:
            raise ValueError(f"category không hợp lệ: {category!r}")
        selected_category = cleaned_cat
    top_k = _validate_positive_int(top_k, "top_k")
    validated_limit = _validate_optional_limit(limit)

    active_rules: GradingRules | None = None
    if enable_tools:
        if rules is not None:
            active_rules = rules
        elif rules_path is not None:
            active_rules = load_rules(rules_path)
        else:
            active_rules = load_rules()

    cfg = settings or Settings()
    if min_score is not None:
        if (
            isinstance(min_score, bool)
            or not isinstance(min_score, (int, float))
            or not math.isfinite(min_score)
        ):
            raise ValueError(f"min_score không hợp lệ: {min_score!r}")
        effective_min_score = float(min_score)
    else:
        effective_min_score = cfg.min_score

    context_rows = _load_jsonl(contexts_path)
    if selected_category is not None:
        context_rows = [r for r in context_rows if r.get("category") == selected_category]
    if validated_limit is not None:
        context_rows = context_rows[:validated_limit]
    _ensure_no_test_split(context_rows, allow_test_split)

    expected_splits = {str(r.get("split")) for r in context_rows if r.get("split") is not None}
    expected_embeds = {
        _resolve_row_str(r, "embed_model", cfg.embed_model) for r in context_rows
    }
    expected_rerank_cands = {
        _resolve_row_positive_int(r, "rerank_candidates", cfg.rerank_candidates)
        for r in context_rows
    }
    expected_modes = {_resolve_row_str(r, "retriever_mode", "dense") for r in context_rows}
    expected_ranking_profiles = {
        _resolve_required_row_str(r, "ranking_profile")
        for r in context_rows
        if "ranking_profile" in r
    }
    expected_index_shas = {
        _resolve_optional_str(r, "index_chunks_sha256")
        for r in context_rows
        if "index_chunks_sha256" in r
    }
    expected_rerank_models = {
        _normalize_rerank_label(_resolve_row_str(r, "rerank_model", "none"))
        for r in context_rows
    }
    expected_chunk_tokens = {
        _validate_positive_int(r["chunk_max_tokens"], "chunk_max_tokens")
        for r in context_rows
        if r.get("chunk_max_tokens") is not None
    }
    expected_rw_enabled = {_resolve_row_bool(r, "rewrite_enabled", False) for r in context_rows}
    expected_rw_backends = {_resolve_row_str(r, "rewrite_backend", "none") for r in context_rows}
    expected_abbr_hashes = {
        _resolve_row_str(r, "abbreviations_hash", "none") for r in context_rows
    }
    if (
        len(expected_embeds) > 1
        or len(expected_rerank_cands) > 1
        or len(expected_modes) > 1
        or len(expected_ranking_profiles) > 1
        or len(expected_index_shas) > 1
        or len(expected_rerank_models) > 1
        or len(expected_chunk_tokens) > 1
        or len(expected_rw_enabled) > 1
        or len(expected_rw_backends) > 1
        or len(expected_abbr_hashes) > 1
    ):
        raise ValueError(
            f"Dữ liệu {contexts_path} bị trộn siêu dữ liệu truy xuất "
            "(embed_model/retriever_mode/ranking_profile/index_chunks_sha256/"
            "rerank_model/rerank_candidates/chunk_max_tokens/"
            "rewrite_enabled/rewrite_backend/abbreviations_hash)."
        )
    if (
        expected_modes == {"hybrid"}
        and expected_rerank_models == {"none"}
        and effective_min_score > _MAX_HYBRID_RRF_SCORE
    ):
        safe_max = math.floor(_MAX_HYBRID_RRF_SCORE * 10000) / 10000
        raise ValueError(
            f"min_score={effective_min_score} vượt quá điểm RRF tối đa "
            f"({_MAX_HYBRID_RRF_SCORE:.6f}) cho contexts hybrid không có reranker; "
            f"hãy truyền --min-score 0.0 (hoặc <= {safe_max:.4f})."
        )
    for row in context_rows:
        ctx_top_k = row.get("top_k")
        if isinstance(ctx_top_k, int) and not isinstance(ctx_top_k, bool) and ctx_top_k < top_k:
            raise ValueError(
                f"top_k={top_k} vượt quá số kết quả truy xuất trong "
                f"{contexts_path} (top_k={ctx_top_k})."
            )

    done_ids: set[str] = set()
    if out_path.is_file():
        existing_rows = _load_jsonl(out_path)
        _ensure_no_test_split(existing_rows, allow_test_split)
        expected_model_id = (
            (llm.model_id if llm is not None else _expected_model_id(selected_backend, cfg))
            if existing_rows
            else None
        )
        out_embeds_seen: set[str] = set()
        out_rc_seen: set[int] = set()
        out_modes_seen: set[str] = set()
        out_rp_seen: set[str] = set()
        out_index_sha_seen: set[str | None] = set()
        out_rm_seen: set[str] = set()
        out_chunk_tokens_seen: set[int] = set()
        out_rw_enabled_seen: set[bool] = set()
        out_rw_backend_seen: set[str] = set()
        out_abbr_hash_seen: set[str] = set()
        for row in existing_rows:
            row_backend = row.get("generator_backend")
            if isinstance(row_backend, str) and row_backend != selected_backend:
                raise ValueError(
                    f"Không thể resume {out_path}: backend hiện có "
                    f"({row_backend!r}) khác {selected_backend!r}."
                )
            row_generator = row.get("generator")
            if (
                expected_model_id is not None
                and isinstance(row_generator, str)
                and row_generator.strip() != expected_model_id
            ):
                raise ValueError(
                    f"Không thể resume {out_path}: generator hiện có "
                    f"({row_generator!r}) khác {expected_model_id!r}."
                )
            row_split = row.get("split")
            if row_split is not None and expected_splits and str(row_split) not in expected_splits:
                raise ValueError(
                    f"Không thể resume {out_path}: split hiện có "
                    f"({row_split!r}) không khớp contexts."
                )
            row_top_k = row.get("top_k")
            if row_top_k is not None and row_top_k != top_k:
                raise ValueError(
                    f"Không thể resume {out_path}: top_k hiện có ({row_top_k!r}) khác {top_k!r}."
                )
            row_embed = row.get("embed_model")
            if row_embed is not None:
                row_embed_str = str(row_embed)
                if expected_embeds and row_embed_str not in expected_embeds:
                    raise ValueError(
                        f"Không thể resume {out_path}: embed_model hiện có "
                        f"({row_embed!r}) không khớp contexts."
                    )
                out_embeds_seen.add(row_embed_str)
            row_rc = row.get("rerank_candidates")
            if row_rc is not None:
                rc_val = _validate_positive_int(row_rc, "rerank_candidates")
                if expected_rerank_cands and rc_val not in expected_rerank_cands:
                    raise ValueError(
                        f"Không thể resume {out_path}: rerank_candidates hiện có "
                        f"({rc_val!r}) không khớp contexts."
                    )
                out_rc_seen.add(rc_val)
            row_mode = _resolve_row_str(row, "retriever_mode", "dense")
            if expected_modes and row_mode not in expected_modes:
                raise ValueError(
                    f"Không thể resume {out_path}: retriever_mode hiện có "
                    f"({row_mode!r}) không khớp contexts."
                )
            out_modes_seen.add(row_mode)
            if "ranking_profile" in row:
                row_rp = _resolve_required_row_str(row, "ranking_profile")
                if expected_ranking_profiles and row_rp not in expected_ranking_profiles:
                    raise ValueError(
                        f"Không thể resume {out_path}: ranking_profile hiện có "
                        f"({row_rp!r}) không khớp contexts."
                    )
                out_rp_seen.add(row_rp)
            if "index_chunks_sha256" in row:
                row_sha = _resolve_optional_str(row, "index_chunks_sha256")
                if expected_index_shas and row_sha not in expected_index_shas:
                    raise ValueError(
                        f"Không thể resume {out_path}: index_chunks_sha256 hiện có "
                        f"({row_sha!r}) không khớp contexts."
                    )
                out_index_sha_seen.add(row_sha)
            row_rm = _normalize_rerank_label(_resolve_row_str(row, "rerank_model", "none"))
            if expected_rerank_models and row_rm not in expected_rerank_models:
                raise ValueError(
                    f"Không thể resume {out_path}: rerank_model hiện có "
                    f"({row_rm!r}) không khớp contexts."
                )
            out_rm_seen.add(row_rm)
            row_ct = row.get("chunk_max_tokens")
            if row_ct is not None:
                ct_val = _validate_positive_int(row_ct, "chunk_max_tokens")
                if expected_chunk_tokens and ct_val not in expected_chunk_tokens:
                    raise ValueError(
                        f"Không thể resume {out_path}: chunk_max_tokens hiện có "
                        f"({ct_val!r}) không khớp contexts."
                    )
                out_chunk_tokens_seen.add(ct_val)
            row_rw_flag = _resolve_row_bool(row, "rewrite_enabled", False)
            if expected_rw_enabled and row_rw_flag not in expected_rw_enabled:
                raise ValueError(
                    f"Không thể resume {out_path}: rewrite_enabled hiện có "
                    f"({row_rw_flag!r}) không khớp contexts."
                )
            out_rw_enabled_seen.add(row_rw_flag)
            row_rw_b = _resolve_row_str(row, "rewrite_backend", "none")
            if expected_rw_backends and row_rw_b not in expected_rw_backends:
                raise ValueError(
                    f"Không thể resume {out_path}: rewrite_backend hiện có "
                    f"({row_rw_b!r}) không khớp contexts."
                )
            out_rw_backend_seen.add(row_rw_b)
            row_ah = _resolve_row_str(row, "abbreviations_hash", "none")
            if expected_abbr_hashes and row_ah not in expected_abbr_hashes:
                raise ValueError(
                    f"Không thể resume {out_path}: abbreviations_hash hiện có "
                    f"({row_ah!r}) không khớp contexts."
                )
            out_abbr_hash_seen.add(row_ah)
            row_tools = _resolve_row_bool(row, "tools_enabled", False)
            if row_tools != bool(enable_tools):
                raise ValueError(
                    f"Không thể resume {out_path}: tools_enabled hiện có "
                    f"({row_tools!r}) khác {bool(enable_tools)!r}."
                )
            if (
                enable_tools
                and row.get("tool_calls")
                and (not isinstance(row.get("tool_outputs"), list) or not row["tool_outputs"])
            ):
                raise ValueError(
                    f"Không thể resume {out_path}: dòng cũ {row.get('id')!r} có tool_calls "
                    "nhưng thiếu hoặc rỗng trường tool_outputs."
                )
            if selected_category is not None:
                row_cat = row.get("category")
                if row_cat is not None and str(row_cat) != selected_category:
                    raise ValueError(
                        f"Không thể resume {out_path}: category hiện có "
                        f"({row_cat!r}) khác {selected_category!r}."
                    )
            row_min_score = row.get("min_score")
            if isinstance(row_min_score, (int, float)) and not isinstance(row_min_score, bool):
                if abs(float(row_min_score) - effective_min_score) > 1e-9:
                    raise ValueError(
                        f"Không thể resume {out_path}: min_score hiện có "
                        f"({row_min_score!r}) khác {effective_min_score!r}."
                    )
            rid = row.get("id")
            if isinstance(rid, str):
                done_ids.add(rid)
        if (
            len(out_embeds_seen) > 1
            or len(out_rc_seen) > 1
            or len(out_modes_seen) > 1
            or len(out_rp_seen) > 1
            or len(out_index_sha_seen) > 1
            or len(out_rm_seen) > 1
            or len(out_chunk_tokens_seen) > 1
            or len(out_rw_enabled_seen) > 1
            or len(out_rw_backend_seen) > 1
            or len(out_abbr_hash_seen) > 1
        ):
            raise ValueError(
                f"Không thể resume {out_path}: trộn embed_model, retriever_mode, "
                "ranking_profile, index_chunks_sha256, rerank_model, rerank_candidates, "
                "chunk_max_tokens hoặc cấu hình rewrite."
            )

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
                active_llm = stack.enter_context(
                    CachingLLM(base_llm, cache_path, max_rpm=max_rpm, owns_inner=False)
                )
            else:
                active_llm = base_llm

            for row in pending:
                retrieved = _deserialize_retrieved_chunks(row.get("retrieved_chunks") or [])
                tracker = _UsageTrackingLLM(active_llm)
                row_embed_model = _resolve_row_str(row, "embed_model", cfg.embed_model)
                row_rerank_cands = _resolve_row_positive_int(
                    row, "rerank_candidates", cfg.rerank_candidates
                )
                pipeline = RagPipeline(
                    retriever=_PrecomputedRetriever(retrieved),
                    llm=tracker,
                    min_score=effective_min_score,
                    top_k=top_k,
                    rerank_candidates=row_rerank_cands,
                    enable_rewrite=False,
                    rules=active_rules,
                )
                history = _parse_history_messages(row.get("history"))
                cohort_raw = row.get("cohort")
                cohort = (
                    cohort_raw
                    if isinstance(cohort_raw, int) and not isinstance(cohort_raw, bool)
                    else None
                )
                t0 = time.perf_counter()
                ans = pipeline.answer(str(row["question"]), history=history, cohort=cohort)
                wall_s = time.perf_counter() - t0
                all_responses = tracker.responses
                all_tool_calls = [tc for resp in all_responses for tc in resp.tool_calls]
                total_latency_s = (
                    sum(resp.latency_s for resp in all_responses) if all_responses else wall_s
                )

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
                            "issued_date": s.issued_date,
                            "doc_type": s.doc_type,
                            "doc_tier": s.doc_tier,
                            "freshness": s.freshness,
                            "superseded_by": s.superseded_by,
                        }
                        for s in ans.sources
                    ],
                    "contexts": [format_chunk_block(rc) for rc in selected_chunks],
                    "retrieved_chunks": row.get("retrieved_chunks") or [],
                    "generator": active_llm.model_id,
                    "generator_backend": selected_backend,
                    "embed_model": row_embed_model,
                    "retriever_mode": _resolve_row_str(row, "retriever_mode", "dense"),
                    "rerank_model": _normalize_rerank_label(
                        _resolve_row_str(row, "rerank_model", "none")
                    ),
                    "rewrite_enabled": _resolve_row_bool(row, "rewrite_enabled", False),
                    "rewrite_backend": _resolve_row_str(row, "rewrite_backend", "none"),
                    "abbreviations_hash": _resolve_row_str(row, "abbreviations_hash", "none"),
                    "tools_enabled": bool(enable_tools),
                    "chunk_max_tokens": (
                        _validate_positive_int(row["chunk_max_tokens"], "chunk_max_tokens")
                        if row.get("chunk_max_tokens") is not None
                        else None
                    ),
                    "top_k": top_k,
                    "rerank_candidates": row_rerank_cands,
                    "min_score": effective_min_score,
                    "latency_s": round(total_latency_s, 4),
                    "input_tokens": _sum_optional_ints(
                        [resp.input_tokens for resp in all_responses]
                    ),
                    "output_tokens": _sum_optional_ints(
                        [resp.output_tokens for resp in all_responses]
                    ),
                    "thinking_tokens": _sum_optional_ints(
                        [resp.thinking_tokens for resp in all_responses]
                    ),
                    "tool_calls": [
                        {"name": tc.name, "arguments": tc.arguments} for tc in all_tool_calls
                    ],
                    "tool_outputs": [
                        {"name": te.name, "arguments": te.arguments, "output": te.output}
                        for te in ans.tool_outputs
                    ],
                }
                if "ranking_profile" in row:
                    out_row["ranking_profile"] = _resolve_required_row_str(row, "ranking_profile")
                if "index_chunks_sha256" in row:
                    out_row["index_chunks_sha256"] = _resolve_optional_str(
                        row, "index_chunks_sha256"
                    )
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

    recall_val = float(summary.get("recall_at_k", summary.get("recall_at_5", 0.0)))
    lines = [
        f"# Báo cáo Đánh giá RAG (`split={header['split']}`)",
        "",
        "## Cấu hình & Siêu dữ liệu tái lập",
        f"- **git_sha:** `{header['git_sha']}`",
        f"- **split:** `{header['split']}`",
        f"- **retriever_mode:** `{header.get('retriever_mode', 'dense')}`",
    ]
    if "ranking_profile" in header:
        lines.append(f"- **ranking_profile:** `{header['ranking_profile']}`")
    if header.get("index_chunks_sha256") is not None:
        lines.append(f"- **index_chunks_sha256:** `{header['index_chunks_sha256']}`")
    lines.extend([
        f"- **rewrite_enabled:** `{header.get('rewrite_enabled', False)}`",
        f"- **tools_enabled:** `{header.get('tools_enabled', False)}`",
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
        f"| Recall@{header['top_k']} | **{recall_val * 100:.2f}%** | {recall_note} |",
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
    ])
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
    chunk_max_tokens: int | None = None,
    rerank_model: str = "none",
    allow_test_split: bool = False,
    judge_llm: LLMClient | None = None,
    settings: Settings | None = None,
    scored_items_out: Path | None = None,
    summary_out: Path | None = None,
) -> dict[str, Any]:
    """Score generated answers using a cross-model judge without calling retrieval or generator."""
    selected_judge = judge_backend.strip().lower()
    if selected_judge not in _VALID_BACKENDS:
        raise ValueError(f"judge backend không hợp lệ: {judge_backend!r}")
    validated_limit = _validate_optional_limit(limit)
    explicit_chunk_tokens = (
        _validate_positive_int(chunk_max_tokens, "chunk_max_tokens")
        if chunk_max_tokens is not None
        else None
    )
    normalized_rerank_arg = _normalize_rerank_label(rerank_model)

    rows = _load_jsonl(answers_path)
    if validated_limit is not None:
        rows = rows[:validated_limit]
    if not rows:
        raise ValueError(f"Không có câu trả lời nào trong {answers_path}")
    _ensure_no_test_split(rows, allow_test_split)

    cfg = settings or Settings()
    judge_model_id = (
        judge_llm.model_id
        if judge_llm is not None
        else _expected_model_id(selected_judge, cfg)
    )
    judge_family = _model_family(judge_model_id)
    judge_base = _base_model_name(judge_model_id)

    generator_names: list[str] = []
    splits_seen: set[str] = set()
    top_k_seen: set[int] = set()
    embed_seen: set[str] = set()
    mode_seen: set[str] = set()
    ranking_profile_seen: set[str] = set()
    index_sha_seen: set[str | None] = set()
    rerank_model_seen: set[str] = set()
    explicit_row_rerank_seen: set[str] = set()
    chunk_tokens_seen: set[int] = set()
    rerank_cand_seen: set[int] = set()
    min_score_seen: set[float] = set()
    rw_enabled_seen: set[bool] = set()
    rw_backend_seen: set[str] = set()
    abbr_hash_seen: set[str] = set()
    tools_enabled_seen: set[bool] = set()
    for row in rows:
        if row.get("split") is not None:
            splits_seen.add(str(row["split"]))
        top_k_seen.add(_resolve_row_positive_int(row, "top_k", 5))
        if row.get("embed_model") is not None:
            embed_seen.add(str(row["embed_model"]))
        mode_seen.add(_resolve_row_str(row, "retriever_mode", "dense"))
        if "ranking_profile" in row:
            ranking_profile_seen.add(_resolve_required_row_str(row, "ranking_profile"))
        if "index_chunks_sha256" in row:
            index_sha_seen.add(_resolve_optional_str(row, "index_chunks_sha256"))
        row_rm_norm = _normalize_rerank_label(_resolve_row_str(row, "rerank_model", "none"))
        rerank_model_seen.add(row_rm_norm)
        if row.get("rerank_model") is not None:
            explicit_row_rerank_seen.add(row_rm_norm)
        if row.get("chunk_max_tokens") is not None:
            chunk_tokens_seen.add(
                _validate_positive_int(row["chunk_max_tokens"], "chunk_max_tokens")
            )
        if row.get("rerank_candidates") is not None:
            rerank_cand_seen.add(
                _validate_positive_int(row["rerank_candidates"], "rerank_candidates")
            )
        rw_enabled_seen.add(_resolve_row_bool(row, "rewrite_enabled", False))
        rw_backend_seen.add(_resolve_row_str(row, "rewrite_backend", "none"))
        abbr_hash_seen.add(_resolve_row_str(row, "abbreviations_hash", "none"))
        tools_enabled_seen.add(_resolve_row_bool(row, "tools_enabled", False))
        row_ms = row.get("min_score")
        if isinstance(row_ms, (int, float)) and not isinstance(row_ms, bool):
            min_score_seen.add(round(float(row_ms), 9))

        gen_name = str(row.get("generator") or "").strip()
        gen_backend = _detect_backend(gen_name, row.get("generator_backend"))
        if gen_backend == selected_judge:
            raise ValueError(
                f"Yêu cầu chấm chéo: --judge ({selected_judge!r}) phải khác "
                f"backend sinh ({gen_backend!r}) của generator {gen_name!r}."
            )
        gen_family = _model_family(gen_name)
        if gen_family is not None and gen_family == judge_family:
            raise ValueError(
                f"Yêu cầu chấm chéo: judge ({judge_model_id!r}) cùng họ "
                f"{gen_family!r} với generator ({gen_name!r})."
            )
        gen_base = _base_model_name(gen_name)
        if gen_base and judge_base and gen_base == judge_base:
            raise ValueError(
                f"Yêu cầu chấm chéo: judge ({judge_model_id!r}) trùng tên model gốc "
                f"({gen_base!r}) với generator ({gen_name!r})."
            )
        if gen_name:
            generator_names.append(gen_name)

    unique_generators = {g for g in generator_names if g}
    if len(unique_generators) > 1:
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn nhiều generator ({sorted(unique_generators)})."
        )

    if len(splits_seen) > 1 or len(top_k_seen) > 1:
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn cấu hình "
            f"(splits={sorted(splits_seen)}, top_k={sorted(top_k_seen)})."
        )
    if len(mode_seen) > 1:
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn retriever_mode ({sorted(mode_seen)})."
        )
    if len(ranking_profile_seen) > 1:
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn ranking_profile ({sorted(ranking_profile_seen)})."
        )
    if len(index_sha_seen) > 1:
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn index_chunks_sha256 "
            f"({sorted(str(x) for x in index_sha_seen)})."
        )
    if len(rerank_model_seen) > 1:
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn rerank_model ({sorted(rerank_model_seen)})."
        )
    if (
        len(embed_seen) > 1
        or len(rerank_cand_seen) > 1
        or len(min_score_seen) > 1
        or len(chunk_tokens_seen) > 1
        or len(rw_enabled_seen) > 1
        or len(rw_backend_seen) > 1
        or len(abbr_hash_seen) > 1
        or len(tools_enabled_seen) > 1
    ):
        raise ValueError(
            f"Dữ liệu {answers_path} bị trộn siêu dữ liệu sinh/truy xuất giữa các dòng."
        )
    if (
        normalized_rerank_arg != "none"
        and explicit_row_rerank_seen
        and normalized_rerank_arg not in explicit_row_rerank_seen
    ):
        raise ValueError(
            f"--rerank-model ({normalized_rerank_arg!r}) mâu thuẫn với rerank_model "
            f"đã ghi trong {answers_path} ({sorted(explicit_row_rerank_seen)})."
        )
    if (
        explicit_chunk_tokens is not None
        and chunk_tokens_seen
        and explicit_chunk_tokens not in chunk_tokens_seen
    ):
        raise ValueError(
            f"--chunk-max-tokens ({explicit_chunk_tokens}) mâu thuẫn với chunk_max_tokens "
            f"đã ghi trong {answers_path} ({sorted(chunk_tokens_seen)})."
        )
    resolved_chunk_tokens = (
        explicit_chunk_tokens
        if explicit_chunk_tokens is not None
        else (next(iter(chunk_tokens_seen)) if chunk_tokens_seen else _DEFAULT_CHUNK_MAX_TOKENS)
    )

    with ExitStack() as stack:
        base_judge: Any = judge_llm
        if base_judge is None:
            base_judge = _LazyJudgeClient(selected_judge, cfg)
            stack.callback(base_judge.close)

        active_judge: LLMClient
        if cache_path is not None:
            active_judge = stack.enter_context(
                CachingLLM(base_judge, cache_path, max_rpm=max_rpm, owns_inner=False)
            )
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
        top_k = _resolve_row_positive_int(first_row, "top_k", 5)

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
                if exp_val_raw is None:
                    exp_val = None
                elif isinstance(exp_val_raw, bool) or not isinstance(exp_val_raw, (int, float)):
                    raise ValueError(
                        f"expected_value không hợp lệ ở dòng {row.get('id')}: {exp_val_raw!r}"
                    )
                else:
                    exp_val = float(exp_val_raw)
                tool_results.append(
                    tool_call_correct(expected_tool, exp_val, tcs, str(row.get("answer", "")))
                )

            item_faithful: bool | None = None
            if not did_refuse:
                try:
                    item_faithful = judge_answer_row(row, active_judge)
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

            has_citation = any(
                isinstance(src, Mapping) and bool(src.get("cited"))
                for src in (row.get("sources") or [])
            )
            scored_rows.append(
                {
                    "id": row["id"],
                    "split": row.get("split"),
                    "category": cat,
                    "should_refuse": should_refuse,
                    "refused": did_refuse,
                    "recall_at_k": (
                        recall_at_k(retrieved_chunks, gold_refs, top_k) if eligible else None
                    ),
                    "mrr": reciprocal_rank(retrieved_chunks, gold_refs) if eligible else None,
                    "faithful": item_faithful,
                    "has_citation": has_citation,
                    "question": row.get("question", ""),
                    "history": row.get("history") or [],
                    "answer": row.get("answer", ""),
                    "contexts": row.get("contexts") or [],
                    "tool_outputs": row.get("tool_outputs") or [],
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
        generator_label = next(iter(unique_generators)) if unique_generators else "unknown"
        summary: dict[str, Any] = {
            "total_items": len(rows),
            "top_k": top_k,
            "retrieval_eligible": retrieval_summary["eligible_count"],
            "retrieval_ignored": retrieval_summary["ignored_count"],
            "recall_at_k": retrieval_summary["recall_at_k"],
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
        if top_k == 5:
            summary["recall_at_5"] = retrieval_summary["recall_at_k"]
        effective_rerank_model = (
            normalized_rerank_arg
            if normalized_rerank_arg != "none"
            else _normalize_rerank_label(_resolve_row_str(first_row, "rerank_model", "none"))
        )
        header = {
            "git_sha": _git_short_sha(),
            "split": _resolve_row_str(first_row, "split", "dev"),
            "retriever_mode": _resolve_row_str(first_row, "retriever_mode", "dense"),
            "rewrite_enabled": _resolve_row_bool(first_row, "rewrite_enabled", False),
            "tools_enabled": _resolve_row_bool(first_row, "tools_enabled", False),
            "embed_model": _resolve_row_str(first_row, "embed_model", cfg.embed_model),
            "rerank_model": effective_rerank_model,
            "generator": generator_label,
            "judge": active_judge.model_id,
            "max_tokens": resolved_chunk_tokens,
            "top_k": top_k,
            "rerank_candidates": _resolve_row_positive_int(
                first_row, "rerank_candidates", cfg.rerank_candidates
            ),
            "min_score": _resolve_row_float(first_row, "min_score", cfg.min_score),
        }
        if ranking_profile_seen:
            header["ranking_profile"] = next(iter(ranking_profile_seen))
        if len(index_sha_seen) == 1 and None not in index_sha_seen:
            header["index_chunks_sha256"] = next(iter(index_sha_seen))

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(format_eval_report(summary, header))

        if summary_out is not None:
            summary_out.parent.mkdir(parents=True, exist_ok=True)
            with summary_out.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(
                    {"header": header, "summary": summary},
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.write("\n")

        if scored_items_out is not None:
            scored_items_out.parent.mkdir(parents=True, exist_ok=True)
            with scored_items_out.open("w", encoding="utf-8", newline="\n") as handle:
                for item in scored_rows:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")

        return summary


def evaluate_pre_llm_refusal(
    rows: Sequence[Mapping[str, Any]],
    *,
    min_score: float = 0.05,
    top_k: int = 5,
    rules_loaded: bool = True,
) -> dict[str, Any]:
    """Simulate ``RagPipeline._prepare_turn()`` pre-LLM refusal gate over retrieved rows."""
    if (
        isinstance(min_score, bool)
        or not isinstance(min_score, (int, float))
        or not math.isfinite(min_score)
    ):
        raise ValueError(f"min_score không hợp lệ: {min_score!r}")
    effective_min_score = float(min_score)
    effective_top_k = _validate_positive_int(top_k, "top_k")

    tp = tn = fp = fn = 0
    for row in rows:
        question = str(row.get("question") or "").strip()
        should_refuse = bool(row.get("should_refuse", False))

        if is_prompt_injection(question):
            did_refuse = True
        else:
            intent = classify_intent(question)
            if intent in ("personal_lookup", "out_of_scope"):
                did_refuse = True
            elif intent == "chitchat":
                did_refuse = False
            else:
                allow_calc_without_threshold = intent == "calc" and rules_loaded
                selected = list(row.get("retrieved_chunks") or [])[:effective_top_k]
                finite_scores: list[float] = []
                for item in selected:
                    if isinstance(item, Mapping):
                        raw_score = item.get("score")
                        if (
                            isinstance(raw_score, (int, float))
                            and not isinstance(raw_score, bool)
                            and math.isfinite(float(raw_score))
                        ):
                            finite_scores.append(float(raw_score))
                best_score = max(finite_scores, default=float("-inf"))
                did_refuse = (best_score < effective_min_score) and (
                    not allow_calc_without_threshold
                )

        if should_refuse and did_refuse:
            tp += 1
        elif not should_refuse and not did_refuse:
            tn += 1
        elif not should_refuse and did_refuse:
            fp += 1
        else:
            fn += 1

    total = len(rows)
    expected_refusals = tp + fn
    expected_answers = tn + fp
    return {
        "total": total,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "refusal_accuracy": ((tp + tn) / total) if total else 0.0,
        "oos_recall": (tp / expected_refusals) if expected_refusals else 0.0,
        "fp_rate": (fp / expected_answers) if expected_answers else 0.0,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="3-stage RAG evaluation runner")
    parser.add_argument("--stage", choices=("retrieve", "generate", "score"), required=True)
    parser.add_argument("--goldset", type=Path, default=Path("eval/goldset.jsonl"))
    parser.add_argument("--split", choices=("dev", "test", "beta"), default="dev")
    parser.add_argument("--allow-test-split", action="store_true")
    parser.add_argument("--contexts", type=Path, default=Path("eval/contexts.jsonl"))
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--backend", choices=_VALID_BACKENDS, default="gemini")
    parser.add_argument("--judge", choices=_VALID_BACKENDS)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--max-rpm", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-score", type=float)
    parser.add_argument("--chunk-max-tokens", type=int, default=None)
    parser.add_argument("--retriever-mode", choices=("dense", "hybrid"), default="dense")
    parser.add_argument("--ranking-profile", choices=RANKING_PROFILES, default="tier_l1_l2_year")
    parser.add_argument("--index-dir", type=Path)
    parser.add_argument("--rerank-model", default="none")
    parser.add_argument("--rerank-candidates", type=int)
    parser.add_argument("--category", choices=sorted(_VALID_CATEGORIES))
    parser.add_argument("--enable-rewrite", action="store_true")
    parser.add_argument("--rewrite-backend", choices=_VALID_BACKENDS, default="gemini")
    parser.add_argument("--rewrite-cache", type=Path)
    parser.add_argument("--abbreviations", type=Path)
    parser.add_argument("--enable-tools", action="store_true")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--scored-items-out", type=Path)
    parser.add_argument("--summary-out", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.stage == "retrieve":
        rw_cache = (
            args.rewrite_cache
            if args.rewrite_cache is not None
            else (
                Path(f"eval/cache_rewrite_{args.rewrite_backend}.jsonl")
                if args.enable_rewrite
                else None
            )
        )
        run_retrieve_stage(
            args.goldset,
            args.out,
            split=args.split,
            top_k=args.top_k,
            limit=args.limit,
            allow_test_split=args.allow_test_split,
            category=args.category,
            retriever_mode=args.retriever_mode,
            ranking_profile=args.ranking_profile,
            index_dir=args.index_dir,
            rerank_model=args.rerank_model,
            rerank_candidates=args.rerank_candidates,
            enable_rewrite=args.enable_rewrite,
            rewrite_backend=args.rewrite_backend,
            rewrite_cache_path=rw_cache,
            rewrite_max_rpm=args.max_rpm,
            abbreviations_path=args.abbreviations,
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
            category=args.category,
            min_score=args.min_score,
            top_k=args.top_k,
            enable_tools=args.enable_tools,
            rules_path=args.rules,
            allow_test_split=args.allow_test_split,
        )
        return 0
    if args.stage == "score":
        if args.answers is None or args.judge is None:
            parser.error("--stage score yêu cầu cả --answers và --judge.")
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
            allow_test_split=args.allow_test_split,
            scored_items_out=args.scored_items_out,
            summary_out=args.summary_out,
        )
        faith_str = (
            f"{summary['faithfulness']:.4f}"
            if summary["faithfulness"] is not None
            else "N/A"
        )
        print(
            f"[score] items={summary['total_items']} "
            f"Recall@{summary['top_k']}={summary['recall_at_k']:.4f} "
            f"MRR={summary['mrr']:.4f} Faithfulness={faith_str} "
            f"RefusalAcc={summary['refusal_accuracy']:.4f}"
        )
        return 0
    raise ValueError(f"stage không hợp lệ: {args.stage!r}")


if __name__ == "__main__":
    raise SystemExit(main())
