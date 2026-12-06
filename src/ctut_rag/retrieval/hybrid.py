from collections.abc import Sequence
from typing import TYPE_CHECKING

from ctut_rag.retrieval.bm25 import Bm25Index, _reject_bool_int
from ctut_rag.retrieval.store import RetrievedChunk

if TYPE_CHECKING:
    from ctut_rag.generation.pipeline import Retriever


def rrf_fuse(
    rankings: Sequence[Sequence[RetrievedChunk]],
    k: int = 60,
    top_n: int | None = None,
) -> list[RetrievedChunk]:
    """Combine ranked result lists using Reciprocal Rank Fusion: sum(1 / (k + rank))."""
    if _reject_bool_int(k, name="k") < 1:
        raise ValueError(f"k phải >= 1, nhận {k!r}.")
    if top_n is not None and _reject_bool_int(top_n, name="top_n") < 0:
        raise ValueError(f"top_n phải >= 0, nhận {top_n!r}.")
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

    ordered_ids = sorted(
        fused_scores.keys(),
        key=lambda cid: (-fused_scores[cid], best_rank[cid], first_seen[cid], cid),
    )
    if top_n is not None:
        ordered_ids = ordered_ids[:top_n]
    return [
        RetrievedChunk(chunk=chunks_by_id[cid].chunk, score=fused_scores[cid])
        for cid in ordered_ids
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
        candidate_multiplier: int = 2,
    ) -> None:
        if _reject_bool_int(rrf_k, name="rrf_k") < 1:
            raise ValueError(f"rrf_k phải >= 1, nhận {rrf_k!r}.")
        if _reject_bool_int(candidate_multiplier, name="candidate_multiplier") < 1:
            raise ValueError(f"candidate_multiplier phải >= 1, nhận {candidate_multiplier!r}.")
        self.dense = dense
        self.bm25 = bm25
        self.rrf_k = rrf_k
        self.only_effective = only_effective
        self.candidate_multiplier = candidate_multiplier

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        """Fetch candidates from dense & BM25 indexes and fuse them with RRF."""
        _reject_bool_int(k, name="k")
        if cohort is not None:
            _reject_bool_int(cohort, name="cohort")

        cleaned = query.strip()
        if not cleaned or k < 1:
            return []

        pool_k = max(k * self.candidate_multiplier, k)
        dense_hits = self.dense.retrieve(cleaned, k=pool_k, cohort=cohort)
        bm25_hits = self.bm25.search(
            cleaned,
            k=pool_k,
            only_effective=self.only_effective,
            cohort=cohort,
        )
        return rrf_fuse([dense_hits, bm25_hits], k=self.rrf_k, top_n=k)
