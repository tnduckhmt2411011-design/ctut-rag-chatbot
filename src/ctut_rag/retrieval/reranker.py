import gc
import inspect
import math
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from ctut_rag._validation import require_int
from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.hybrid import _validate_unit_weight, _validate_unit_weight_map
from ctut_rag.retrieval.store import RetrievedChunk
from ctut_rag.retrieval.year_boost import extract_academic_years, resolve_year_multipliers

DEFAULT_RERANK_TIER_ORDERING: dict[str, float] = {
    "primary": 1.0,
    "handbook": 0.95,
    "report": 0.80,
}
DEFAULT_RERANK_SUPERSEDED_ORDERING: float = 0.90
DEFAULT_RERANK_YEAR_MISMATCH_ORDERING: float = 0.85
DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC: int = 1


def _coerce_logit(value: Any) -> float:
    if hasattr(value, "item") and callable(value.item):
        return float(value.item())
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        if len(value) != 1:
            raise ValueError(f"Mỗi logit reranker phải là 1 giá trị đơn, nhận {value!r}.")
        return float(value[0])
    return float(value)


def _sigmoid(value: float) -> float:
    if math.isnan(value):
        return 0.0
    if value >= 0.0:
        if value > 709.0:
            return 1.0
        return 1.0 / (1.0 + math.exp(-value))
    if value < -709.0:
        return 0.0
    exp_val = math.exp(value)
    return exp_val / (1.0 + exp_val)


def _load_cross_encoder(
    model_name: str,
    *,
    max_length: int,
    torch_threads: int | None,
) -> Any:
    import torch
    from sentence_transformers import CrossEncoder

    if torch_threads is not None:
        torch.set_num_threads(torch_threads)
    # Force Identity activation so raw logits are passed to _sigmoid() once (sentence-transformers
    # 6.x defaults activation_fn=None to Sigmoid, which would otherwise apply double-sigmoid).
    return CrossEncoder(
        model_name,
        device="cpu",
        max_length=max_length,
        activation_fn=torch.nn.Identity(),
    )


class CrossEncoderReranker:
    """Lazy-loading CPU cross-encoder reranker producing unit-interval sigmoid scores."""

    def __init__(
        self,
        model_name: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        *,
        model: Any | None = None,
        max_length: int = 512,
        batch_size: int = 16,
        torch_threads: int | None = None,
        tier_ordering_weights: Mapping[str, float] | None = None,
        superseded_ordering_weight: float = 1.0,
        year_mismatch_ordering_weight: float = DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
        enable_year_aware_ordering: bool = False,
        max_handbook_chunks_per_doc: int | None = None,
    ) -> None:
        if not model_name.strip():
            raise ValueError("model_name must be non-empty")
        if require_int(max_length, name="max_length") < 1:
            raise ValueError(f"max_length phải >= 1, nhận {max_length!r}.")
        if require_int(batch_size, name="batch_size") < 1:
            raise ValueError(f"batch_size phải >= 1, nhận {batch_size!r}.")
        if torch_threads is not None and require_int(torch_threads, name="torch_threads") < 1:
            raise ValueError(f"torch_threads phải >= 1, nhận {torch_threads!r}.")
        validated_tier_ordering = _validate_unit_weight_map(
            tier_ordering_weights,
            name="tier_ordering_weights",
        )
        validated_superseded_ordering = _validate_unit_weight(
            superseded_ordering_weight,
            name="superseded_ordering_weight",
        )
        validated_year_mismatch_ordering = _validate_unit_weight(
            year_mismatch_ordering_weight,
            name="year_mismatch_ordering_weight",
        )
        if not isinstance(enable_year_aware_ordering, bool):
            raise ValueError(
                f"enable_year_aware_ordering phải là bool, nhận {enable_year_aware_ordering!r}."
            )
        if max_handbook_chunks_per_doc is not None and require_int(
            max_handbook_chunks_per_doc,
            name="max_handbook_chunks_per_doc",
        ) < 1:
            raise ValueError(
                f"max_handbook_chunks_per_doc phải >= 1, nhận {max_handbook_chunks_per_doc!r}."
            )

        self.model_name = model_name.strip()
        self._max_length = max_length
        self.batch_size = batch_size
        self._torch_threads = torch_threads
        self.tier_ordering_weights = validated_tier_ordering
        self.superseded_ordering_weight = validated_superseded_ordering
        self.year_mismatch_ordering_weight = validated_year_mismatch_ordering
        self.enable_year_aware_ordering = enable_year_aware_ordering
        self.max_handbook_chunks_per_doc = max_handbook_chunks_per_doc
        self._model: Any | None = model
        self._owns_model = model is None
        self._model_lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> "CrossEncoderReranker":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("CrossEncoderReranker is closed")

    def _get_model_locked(self) -> Any:
        self._ensure_open()
        if self._model is None:
            self._model = _load_cross_encoder(
                self.model_name,
                max_length=self._max_length,
                torch_threads=self._torch_threads,
            )
        return self._model

    def _predict_raw(self, model: Any, pairs: list[tuple[str, str]]) -> Sequence[float]:
        predict_fn = model.predict
        try:
            sig = inspect.signature(predict_fn)
            params = sig.parameters
            accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            kwargs: dict[str, Any] = {}
            if accepts_kwargs or "batch_size" in params:
                kwargs["batch_size"] = self.batch_size
            if accepts_kwargs or "show_progress_bar" in params:
                kwargs["show_progress_bar"] = False
            if kwargs:
                return predict_fn(pairs, **kwargs)
        except (TypeError, ValueError):
            pass
        return predict_fn(pairs)

    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedChunk],
        top_n: int = 5,
    ) -> list[RetrievedChunk]:
        """Score (query, candidate.text) pairs and return top-N candidates with sigmoid scores."""
        if require_int(top_n, name="top_n") < 0:
            raise ValueError(f"top_n phải >= 0, nhận {top_n!r}.")
        self._ensure_open()
        cleaned = query.strip()
        if not cleaned or not candidates or top_n == 0:
            return []

        deduped: list[RetrievedChunk] = []
        seen_ids: set[str] = set()
        for item in candidates:
            if item.chunk.id in seen_ids:
                continue
            seen_ids.add(item.chunk.id)
            deduped.append(item)

        pairs = [(cleaned, item.chunk.text) for item in deduped]
        with self._model_lock:
            model = self._get_model_locked()
            raw_logits = self._predict_raw(model, pairs)
        if len(raw_logits) != len(deduped):
            raise ValueError(
                f"Reranker trả về {len(raw_logits)} điểm cho {len(deduped)} cặp ứng viên."
            )

        q_years = (
            extract_academic_years(cleaned) if self.enable_year_aware_ordering else frozenset()
        )
        scored: list[tuple[float, float, int, Chunk]] = []
        for idx, (item, logit) in enumerate(zip(deduped, raw_logits, strict=True)):
            raw_score = _sigmoid(_coerce_logit(logit))
            chunk = item.chunk
            tier_w = (
                self.tier_ordering_weights.get(chunk.doc_tier, 1.0)
                if self.tier_ordering_weights is not None
                else 1.0
            )
            sup_w, year_w = resolve_year_multipliers(
                chunk.title,
                chunk.superseded_by,
                q_years,
                base_superseded_weight=self.superseded_ordering_weight,
                year_mismatch_weight=self.year_mismatch_ordering_weight,
            )
            # Keep raw sigmoid score untouched for refusal gating; apply tie-breaking multiplier
            # solely to sort order.
            scored.append((raw_score * tier_w * sup_w * year_w, raw_score, idx, chunk))
        scored.sort(key=lambda row: (-row[0], row[2]))

        if self.max_handbook_chunks_per_doc is None:
            chosen = scored[:top_n]
        else:
            selected: list[tuple[float, float, int, Chunk]] = []
            overflow: list[tuple[float, float, int, Chunk]] = []
            handbook_counts: dict[str, int] = {}
            for row in scored:
                ch = row[3]
                if ch.doc_tier == "handbook":
                    seen_count = handbook_counts.get(ch.doc_id, 0)
                    if seen_count >= self.max_handbook_chunks_per_doc:
                        overflow.append(row)
                        continue
                    handbook_counts[ch.doc_id] = seen_count + 1
                selected.append(row)
                if len(selected) >= top_n:
                    break
            if len(selected) < top_n:
                selected.extend(overflow[: top_n - len(selected)])
            chosen = selected

        return [RetrievedChunk(chunk=ch, score=raw_score) for _, raw_score, _, ch in chosen]

    def warmup(self) -> None:
        """Eagerly load the cross-encoder model under the shared model lock."""
        self._ensure_open()
        with self._model_lock:
            self._get_model_locked()

    def close(self) -> None:
        """Release underlying CrossEncoder model references to free RAM."""
        with self._model_lock:
            self._closed = True
            should_gc = self._owns_model and self._model is not None
            if self._owns_model:
                self._model = None
        if should_gc:
            gc.collect()


Reranker = CrossEncoderReranker
