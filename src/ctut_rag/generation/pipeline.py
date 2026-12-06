import math
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ctut_rag.generation.prompts import REFUSAL_TEXT, build_messages
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMClient, Message
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore

_CITATION_RE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")


@runtime_checkable
class Retriever(Protocol):
    """Protocol for chunk retrievers used by ``RagPipeline``."""

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]: ...


@runtime_checkable
class Reranker(Protocol):
    """Protocol for optional cross-encoder rerankers plugged into ``RagPipeline``."""

    def rerank(
        self,
        query: str,
        candidates: list[RetrievedChunk],
        top_n: int = 5,
    ) -> list[RetrievedChunk]: ...


class DenseRetriever:
    """Vector-search retriever backed by ``Embedder`` and ``VectorStore``."""

    def __init__(
        self,
        embedder: Embedder,
        store: VectorStore,
        *,
        only_effective: bool = True,
    ) -> None:
        self.embedder = embedder
        self.store = store
        self.only_effective = only_effective

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        """Embed the query (bypassing disk cache) and search ``VectorStore``."""
        cleaned = query.strip()
        if not cleaned or k < 1:
            return []
        if hasattr(self.embedder, "embed_query"):
            vector = self.embedder.embed_query(cleaned)
        else:
            vector = self.embedder.embed([cleaned])[0]
        return self.store.search(
            vector,
            k=k,
            only_effective=self.only_effective,
            cohort=cohort,
        )


@dataclass(slots=True)
class Source:
    """Normalized citation or retrieved reference returned with a RAG answer."""

    doc_id: str
    title: str
    article: str | None
    page: int | None
    source_url: str | None
    snippet: str
    cited: bool


@dataclass(slots=True)
class Answer:
    """Structured RAG pipeline output."""

    text: str
    sources: list[Source]
    refused: bool


def extract_cited_indices(text: str, max_index: int) -> list[int]:
    """Extract 1-based citation markers `[n]` within ``1..max_index`` in appearance order."""
    if max_index < 1 or not text:
        return []
    seen: set[int] = set()
    ordered: list[int] = []
    for match in _CITATION_RE.finditer(text):
        for raw_num in re.split(r"[,;]", match.group(1)):
            stripped = raw_num.strip()
            if not stripped:
                continue
            idx = int(stripped)
            if 1 <= idx <= max_index and idx not in seen:
                seen.add(idx)
                ordered.append(idx)
    return ordered


def _make_snippet(text: str, max_chars: int = 300) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed
    cut = collapsed[:max_chars].rsplit(" ", 1)[0].strip()
    if not cut:
        cut = collapsed[:max_chars]
    return f"{cut}..."


def _chunk_to_source(chunk: Chunk, *, cited: bool) -> Source:
    return Source(
        doc_id=chunk.doc_id,
        title=chunk.title,
        article=chunk.article,
        page=chunk.page,
        source_url=chunk.source_url,
        snippet=_make_snippet(chunk.text),
        cited=cited,
    )


class RagPipeline:
    """End-to-end RAG orchestrator: retrieve → optional rerank → threshold → generate → cite."""

    def __init__(
        self,
        retriever: Retriever,
        llm: LLMClient,
        reranker: Reranker | None = None,
        min_score: float = 0.35,
        top_k: int = 5,
        rerank_candidates: int = 30,
    ) -> None:
        if not math.isfinite(min_score) or not (0.0 <= min_score <= 1.0):
            raise ValueError("min_score phải nằm trong [0.0, 1.0].")
        if top_k < 1:
            raise ValueError("top_k phải >= 1.")
        if rerank_candidates < 1:
            raise ValueError("rerank_candidates phải >= 1.")

        self.retriever = retriever
        self.llm = llm
        self.reranker = reranker
        self.min_score = float(min_score)
        self.top_k = top_k
        self.rerank_candidates = rerank_candidates

    def answer(
        self,
        question: str,
        history: list[Message] | None = None,
        cohort: int | None = None,
    ) -> Answer:
        """Answer a student question grounded in retrieved CTUT documents, or refuse cleanly."""
        cleaned = question.strip()
        if not cleaned:
            raise ValueError("Câu hỏi không được rỗng.")

        if self.reranker is not None:
            fetch_k = max(self.rerank_candidates, self.top_k)
        else:
            fetch_k = self.top_k
        retrieved = self.retriever.retrieve(cleaned, k=fetch_k, cohort=cohort)
        if not retrieved:
            return Answer(text=REFUSAL_TEXT, sources=[], refused=True)

        if self.reranker is not None:
            reranked = self.reranker.rerank(cleaned, retrieved, top_n=self.top_k)
            selected = list(reranked)[: self.top_k]
        else:
            selected = list(retrieved[: self.top_k])

        if not selected:
            return Answer(text=REFUSAL_TEXT, sources=[], refused=True)

        best_score = max(
            (item.score for item in selected if math.isfinite(item.score)),
            default=float("-inf"),
        )
        if best_score < self.min_score:
            return Answer(text=REFUSAL_TEXT, sources=[], refused=True)

        messages = build_messages(cleaned, selected, history=history, cohort=cohort)
        response = self.llm.generate(messages)
        answer_text = response.text.strip()
        if not answer_text:
            return Answer(text=REFUSAL_TEXT, sources=[], refused=True)

        cited_indices = extract_cited_indices(answer_text, max_index=len(selected))
        if cited_indices:
            sources = [
                _chunk_to_source(selected[idx - 1].chunk, cited=True) for idx in cited_indices
            ]
        else:
            sources = [_chunk_to_source(item.chunk, cited=False) for item in selected]

        return Answer(text=answer_text, sources=sources, refused=False)
