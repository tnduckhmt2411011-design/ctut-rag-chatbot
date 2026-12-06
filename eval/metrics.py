import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import ToolCall

_NUMBER_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


class GoldRef(TypedDict, total=False):
    """Chunk-size-independent gold reference anchored to document/article/quote."""

    doc_id: str
    article: str | None
    quote: str | None


def normalize_text(text: str) -> str:
    """Normalize text with Unicode NFC, lowercase, and collapsed whitespace."""
    return " ".join(unicodedata.normalize("NFC", text).lower().split())


def ref_matches_chunk(ref: Mapping[str, Any], chunk: Chunk) -> bool:
    """Return True if ``chunk`` shares ``doc_id`` and matches ``article`` or ``quote``."""
    if chunk.doc_id != ref.get("doc_id"):
        return False

    article = ref.get("article")
    if isinstance(article, str) and article.strip() and chunk.article:
        if normalize_text(article) == normalize_text(chunk.article):
            return True

    quote = ref.get("quote")
    if isinstance(quote, str) and quote.strip():
        if normalize_text(quote) in normalize_text(chunk.text):
            return True

    return False


def recall_at_k(
    retrieved: Sequence[Chunk],
    gold_refs: Sequence[Mapping[str, Any]],
    k: int,
) -> float:
    """Return ``1.0`` if any chunk in ``retrieved[:k]`` matches any ``gold_refs``, else ``0.0``."""
    if isinstance(k, bool) or not isinstance(k, int):
        raise ValueError(f"k phải là số nguyên, không phải {type(k).__name__}.")
    if k < 1 or not gold_refs:
        return 0.0
    for chunk in retrieved[:k]:
        if any(ref_matches_chunk(ref, chunk) for ref in gold_refs):
            return 1.0
    return 0.0


def reciprocal_rank(
    retrieved: Sequence[Chunk],
    gold_refs: Sequence[Mapping[str, Any]],
) -> float:
    """Return ``1 / rank`` (1-based) of the first matching chunk, or ``0.0``."""
    if not gold_refs:
        return 0.0
    for rank, chunk in enumerate(retrieved, start=1):
        if any(ref_matches_chunk(ref, chunk) for ref in gold_refs):
            return 1.0 / rank
    return 0.0


def is_retrieval_eligible(item: Mapping[str, Any]) -> bool:
    """Return False for out-of-scope, expected-refusal, or unreferenced items."""
    if item.get("category") == "out_of_scope":
        return False
    if bool(item.get("should_refuse")):
        return False
    gold_refs = item.get("gold_refs")
    return (
        isinstance(gold_refs, Sequence)
        and not isinstance(gold_refs, (str, bytes))
        and len(gold_refs) > 0
    )


def _item_retrieved_chunks(item: Mapping[str, Any]) -> Sequence[Chunk]:
    chunks = item.get("retrieved")
    if chunks is None:
        chunks = item.get("chunks")
    return chunks or []


def evaluate_retrieval(items: Sequence[Mapping[str, Any]], k: int = 5) -> dict[str, Any]:
    """Compute mean Recall@k and MRR across retrieval-eligible items only."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("k phải là số nguyên >= 1.")
    recall_scores: list[float] = []
    mrr_scores: list[float] = []
    ignored_count = 0

    for item in items:
        if not is_retrieval_eligible(item):
            ignored_count += 1
            continue
        retrieved = _item_retrieved_chunks(item)
        gold_refs = item.get("gold_refs") or []
        recall_scores.append(recall_at_k(retrieved, gold_refs, k))
        mrr_scores.append(reciprocal_rank(retrieved, gold_refs))

    eligible_count = len(recall_scores)
    return {
        "recall_at_k": (sum(recall_scores) / eligible_count) if eligible_count else 0.0,
        "mrr": (sum(mrr_scores) / eligible_count) if eligible_count else 0.0,
        "eligible_count": eligible_count,
        "ignored_count": ignored_count,
    }


def mean_recall_at_k(items: Sequence[Mapping[str, Any]], k: int) -> float:
    """Return mean Recall@k across retrieval-eligible items, ignoring out-of-scope items."""
    return float(evaluate_retrieval(items, k=k)["recall_at_k"])


def refusal_accuracy(items: Sequence[tuple[bool, bool]]) -> float:
    """Compute fraction of ``(should_refuse, did_refuse)`` pairs that agree."""
    if not items:
        return 0.0
    matches = sum(
        1 for should_refuse, did_refuse in items if bool(should_refuse) == bool(did_refuse)
    )
    return matches / len(items)


def _extract_floats(text: str) -> list[float]:
    values: list[float] = []
    for match in _NUMBER_RE.finditer(text):
        token = match.group(0)
        if "," in token and "." not in token and token.count(",") == 1:
            normalized = token.replace(",", ".")
        else:
            normalized = token
        try:
            parsed = float(normalized)
        except ValueError:
            continue
        if math.isfinite(parsed):
            values.append(parsed)
    return values


def tool_call_correct(
    expected_tool: str | None,
    expected_value: float | None,
    tool_calls: Sequence[ToolCall],
    final_text: str,
) -> bool:
    """Check whether expected tool name (and optional numeric output within 0.01) matched."""
    if expected_tool is None:
        return len(tool_calls) == 0

    if not any(tc.name == expected_tool for tc in tool_calls):
        return False

    if expected_value is None:
        return True
    if (
        isinstance(expected_value, bool)
        or not isinstance(expected_value, (int, float))
        or not math.isfinite(expected_value)
    ):
        raise ValueError(f"expected_value không hợp lệ: {expected_value!r}")

    extracted = _extract_floats(final_text)
    return any(abs(val - expected_value) <= 0.01 + 1e-9 for val in extracted)


def judge_agreement(manual: Sequence[bool], auto: Sequence[bool]) -> float:
    """Compute agreement fraction between human annotations and automated judge labels."""
    if len(manual) != len(auto):
        raise ValueError(
            f"Độ dài manual ({len(manual)}) phải bằng auto ({len(auto)})."
        )
    if not manual:
        return 0.0
    matches = sum(1 for m, a in zip(manual, auto, strict=True) if bool(m) == bool(a))
    return matches / len(manual)
