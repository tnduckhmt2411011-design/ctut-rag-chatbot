import math
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING

from ctut_rag._validation import require_int
from ctut_rag.retrieval.bm25 import Bm25Index
from ctut_rag.retrieval.store import RetrievedChunk
from ctut_rag.retrieval.year_boost import (
    AcademicYear,
    extract_academic_years,
    resolve_year_multipliers,
)

if TYPE_CHECKING:
    from ctut_rag.generation.pipeline import Retriever

DEFAULT_TIER_WEIGHTS: dict[str, float] = {
    "primary": 1.0,
    "handbook": 0.85,
    "report": 0.35,
}
DEFAULT_SUPERSEDED_WEIGHT: float = 0.75
DEFAULT_YEAR_MISMATCH_WEIGHT: float = 0.75


def _validate_unit_weight(value: object, *, name: str) -> float:
    """Ensure ``value`` is a finite number in ``(0.0, 1.0]`` (explicitly rejecting ``bool``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} phải là số thực trong (0.0, 1.0], nhận {value!r}.")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0 or number > 1.0:
        raise ValueError(f"{name} phải nằm trong (0.0, 1.0], nhận {value!r}.")
    return number


def _validate_unit_weight_map(
    weights: Mapping[str, float] | None,
    *,
    name: str,
) -> dict[str, float] | None:
    """Validate every weight in ``weights`` and return a shallow detached copy."""
    if weights is None:
        return None
    return {
        key: _validate_unit_weight(value, name=f"{name}[{key!r}]")
        for key, value in weights.items()
    }


def rrf_fuse(
    rankings: Sequence[Sequence[RetrievedChunk]],
    k: int = 60,
    top_n: int | None = None,
    *,
    tier_weights: Mapping[str, float] | None = None,
    superseded_weight: float = 1.0,
    query_years: AbstractSet[AcademicYear] | None = None,
    year_mismatch_weight: float = 1.0,
    max_report_chunks: int | None = None,
    max_chunks_per_doc: int | None = None,
) -> list[RetrievedChunk]:
    """Combine ranked result lists using weighted Reciprocal Rank Fusion with diversity caps."""
    if require_int(k, name="k") < 1:
        raise ValueError(f"k phải >= 1, nhận {k!r}.")
    if top_n is not None and require_int(top_n, name="top_n") < 0:
        raise ValueError(f"top_n phải >= 0, nhận {top_n!r}.")
    validated_tier_weights = _validate_unit_weight_map(tier_weights, name="tier_weights")
    validated_superseded_weight = _validate_unit_weight(
        superseded_weight,
        name="superseded_weight",
    )
    validated_year_mismatch_weight = _validate_unit_weight(
        year_mismatch_weight,
        name="year_mismatch_weight",
    )
    if max_report_chunks is not None and require_int(
        max_report_chunks,
        name="max_report_chunks",
    ) < 1:
        raise ValueError(f"max_report_chunks phải >= 1, nhận {max_report_chunks!r}.")
    if max_chunks_per_doc is not None and require_int(
        max_chunks_per_doc,
        name="max_chunks_per_doc",
    ) < 1:
        raise ValueError(f"max_chunks_per_doc phải >= 1, nhận {max_chunks_per_doc!r}.")
    if top_n == 0:
        return []

    fused_scores: dict[str, float] = {}
    best_rank: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    chunks_by_id: dict[str, RetrievedChunk] = {}

    seen_counter = 0
    for ranking in rankings:
        seen_in_list: set[str] = set()
        rank = 0
        for item in ranking:
            cid = item.chunk.id
            if cid in seen_in_list:
                continue
            seen_in_list.add(cid)
            rank += 1
            fused_scores[cid] = fused_scores.get(cid, 0.0) + (1.0 / (k + rank))
            if cid not in best_rank or rank < best_rank[cid]:
                best_rank[cid] = rank
            if cid not in chunks_by_id:
                chunks_by_id[cid] = item
                first_seen[cid] = seen_counter
                seen_counter += 1

    active_query_years: AbstractSet[AcademicYear] = query_years or frozenset()
    weighted_scores: dict[str, float] = {}
    for cid, base_score in fused_scores.items():
        chunk = chunks_by_id[cid].chunk
        tier_w = (
            validated_tier_weights.get(chunk.doc_tier, 1.0)
            if validated_tier_weights is not None
            else 1.0
        )
        sup_w, year_w = resolve_year_multipliers(
            chunk.title,
            chunk.superseded_by,
            active_query_years,
            base_superseded_weight=validated_superseded_weight,
            year_mismatch_weight=validated_year_mismatch_weight,
        )
        weighted_scores[cid] = base_score * tier_w * sup_w * year_w

    ordered_ids = sorted(
        weighted_scores.keys(),
        key=lambda cid: (-weighted_scores[cid], best_rank[cid], first_seen[cid], cid),
    )
    if max_report_chunks is None and max_chunks_per_doc is None:
        selected_ids = ordered_ids if top_n is None else ordered_ids[:top_n]
    else:
        selected_ids = []
        overflow_ids: list[str] = []
        report_count = 0
        doc_counts: dict[str, int] = {}
        for cid in ordered_ids:
            chunk = chunks_by_id[cid].chunk
            is_report = chunk.doc_tier == "report"
            over_report = (
                max_report_chunks is not None
                and is_report
                and report_count >= max_report_chunks
            )
            over_doc = (
                max_chunks_per_doc is not None
                and doc_counts.get(chunk.doc_id, 0) >= max_chunks_per_doc
            )
            if over_report or over_doc:
                overflow_ids.append(cid)
                continue
            selected_ids.append(cid)
            if is_report:
                report_count += 1
            doc_counts[chunk.doc_id] = doc_counts.get(chunk.doc_id, 0) + 1
            if top_n is not None and len(selected_ids) >= top_n:
                break
        if top_n is None:
            selected_ids.extend(overflow_ids)
        elif len(selected_ids) < top_n:
            selected_ids.extend(overflow_ids[: top_n - len(selected_ids)])

    return [
        RetrievedChunk(chunk=chunks_by_id[cid].chunk, score=weighted_scores[cid])
        for cid in selected_ids
    ]


class HybridRetriever:
    """Retriever merging dense Qdrant search and BM25 lexical search via RRF."""

    def __init__(
        self,
        dense: "Retriever",
        bm25: Bm25Index,
        *,
        rrf_k: int = 60,
        only_effective: bool = True,
        candidate_multiplier: int = 6,
        min_pool_k: int = 80,
        tier_weights: Mapping[str, float] | None = DEFAULT_TIER_WEIGHTS,
        superseded_weight: float = DEFAULT_SUPERSEDED_WEIGHT,
        year_mismatch_weight: float = DEFAULT_YEAR_MISMATCH_WEIGHT,
        enable_year_boost: bool = False,
        max_report_chunks: int | None = 2,
        max_chunks_per_doc: int | None = 6,
    ) -> None:
        if require_int(rrf_k, name="rrf_k") < 1:
            raise ValueError(f"rrf_k phải >= 1, nhận {rrf_k!r}.")
        if require_int(candidate_multiplier, name="candidate_multiplier") < 1:
            raise ValueError(f"candidate_multiplier phải >= 1, nhận {candidate_multiplier!r}.")
        if require_int(min_pool_k, name="min_pool_k") < 0:
            raise ValueError(f"min_pool_k phải >= 0, nhận {min_pool_k!r}.")
        validated_tier_weights = _validate_unit_weight_map(tier_weights, name="tier_weights")
        validated_superseded_weight = _validate_unit_weight(
            superseded_weight,
            name="superseded_weight",
        )
        validated_year_mismatch_weight = _validate_unit_weight(
            year_mismatch_weight,
            name="year_mismatch_weight",
        )
        if not isinstance(enable_year_boost, bool):
            raise ValueError(
                f"enable_year_boost phải là bool, nhận {enable_year_boost!r}."
            )
        if max_report_chunks is not None and require_int(
            max_report_chunks,
            name="max_report_chunks",
        ) < 1:
            raise ValueError(f"max_report_chunks phải >= 1, nhận {max_report_chunks!r}.")
        if max_chunks_per_doc is not None and require_int(
            max_chunks_per_doc,
            name="max_chunks_per_doc",
        ) < 1:
            raise ValueError(f"max_chunks_per_doc phải >= 1, nhận {max_chunks_per_doc!r}.")

        self.dense = dense
        self.bm25 = bm25
        self.rrf_k = rrf_k
        self.only_effective = only_effective
        self.candidate_multiplier = candidate_multiplier
        self.min_pool_k = min_pool_k
        self.tier_weights = validated_tier_weights
        self.superseded_weight = validated_superseded_weight
        self.year_mismatch_weight = validated_year_mismatch_weight
        self.enable_year_boost = enable_year_boost
        self.max_report_chunks = max_report_chunks
        self.max_chunks_per_doc = max_chunks_per_doc

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        """Fetch candidates from dense & BM25 indexes and fuse them with RRF."""
        require_int(k, name="k")
        if cohort is not None:
            require_int(cohort, name="cohort")

        cleaned = query.strip()
        if not cleaned or k < 1:
            return []

        pool_k = max(k * self.candidate_multiplier, self.min_pool_k, k)
        dense_hits = self.dense.retrieve(cleaned, k=pool_k, cohort=cohort)
        bm25_hits = self.bm25.search(
            cleaned,
            k=pool_k,
            only_effective=self.only_effective,
            cohort=cohort,
        )
        q_years = extract_academic_years(cleaned) if self.enable_year_boost else frozenset()
        return rrf_fuse(
            [dense_hits, bm25_hits],
            k=self.rrf_k,
            top_n=k,
            tier_weights=self.tier_weights,
            superseded_weight=self.superseded_weight,
            query_years=q_years,
            year_mismatch_weight=self.year_mismatch_weight,
            max_report_chunks=self.max_report_chunks,
            max_chunks_per_doc=self.max_chunks_per_doc,
        )
