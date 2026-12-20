import copy
import json
import logging
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Protocol, runtime_checkable

from ctut_rag._redaction import redact_for_log
from ctut_rag._validation import require_int
from ctut_rag.generation.guardrails import (
    CHITCHAT_REPLY,
    PERSONAL_LOOKUP_REPLY,
    PROMPT_INJECTION_REPLY,
    Intent,
    classify_intent,
    is_prompt_injection,
    sanitize_context,
)
from ctut_rag.generation.prompts import REFUSAL_TEXT, build_messages
from ctut_rag.generation.rewrite import expand_abbreviations, rewrite_query
from ctut_rag.ingest.models import Chunk, DocTier, FreshnessTag, compute_freshness
from ctut_rag.llm.base import (
    LLMClient,
    LLMError,
    LLMResponse,
    Message,
    sanitize_error_detail,
)
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import RetrievedChunk, VectorStore
from ctut_rag.tools.registry import TOOL_SPECS, run_tool
from ctut_rag.tools.rules import GradingRules

logger = logging.getLogger(__name__)
_CITATION_RE = re.compile(r"\[\s*(\d+(?:\s*(?:[,;]|[-–])\s*\d+)*)\s*\]")
_MAX_INDEX_DIGITS = 9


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
        require_int(k, name="k")
        if cohort is not None:
            require_int(cohort, name="cohort")

        cleaned = query.strip()
        if not cleaned or k < 1:
            return []
        if hasattr(self.embedder, "embed_query"):
            vector = self.embedder.embed_query(cleaned)
        else:
            vectors = self.embedder.embed([cleaned])
            if not vectors:
                return []
            vector = vectors[0]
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
    issued_date: str | None = None
    doc_type: str | None = None
    doc_tier: DocTier = "primary"
    freshness: FreshnessTag = "current"
    superseded_by: str | None = None


@dataclass(slots=True)
class ToolExecution:
    """Deterministic Python tool invocation and its structured result."""

    name: str
    arguments: dict[str, Any]
    output: dict[str, Any]


@dataclass(slots=True)
class Answer:
    """Structured RAG pipeline output."""

    text: str
    sources: list[Source]
    refused: bool
    tool_outputs: list[ToolExecution] = field(default_factory=list)


@dataclass(slots=True)
class _PreparedTurn:
    """Intermediate validated, retrieved, and sanitized state shared by answer & stream_answer."""

    early_answer: Answer | None = None
    intent: Intent | None = None
    prompt_chunks: list[RetrievedChunk] = None  # type: ignore[assignment]
    messages: list[Message] = None  # type: ignore[assignment]


def _parse_safe_int(token: str) -> int | None:
    stripped = token.strip()
    if not stripped:
        return None
    significant = stripped.lstrip("0")
    if len(significant) > _MAX_INDEX_DIGITS:
        return None
    return 0 if not significant else int(significant)


def extract_cited_indices(text: str, max_index: int) -> list[int]:
    """Extract 1-based citation markers `[n]` or `[a-b]` within ``1..max_index``."""
    if max_index < 1 or not text:
        return []
    seen: set[int] = set()
    ordered: list[int] = []

    def _add(idx: int) -> None:
        if 1 <= idx <= max_index and idx not in seen:
            seen.add(idx)
            ordered.append(idx)

    for match in _CITATION_RE.finditer(text):
        for part in re.split(r"[,;]", match.group(1)):
            cleaned_part = part.strip()
            if not cleaned_part:
                continue
            if "-" in cleaned_part or "–" in cleaned_part:
                bounds = re.split(r"\s*[-–]\s*", cleaned_part)
                if len(bounds) != 2:
                    continue
                start = _parse_safe_int(bounds[0])
                end = _parse_safe_int(bounds[1])
                if start is not None and end is not None and 1 <= start <= end <= max_index:
                    for idx in range(start, end + 1):
                        _add(idx)
                continue
            idx = _parse_safe_int(cleaned_part)
            if idx is not None:
                _add(idx)
    return ordered


def _has_substantive_history(history: list[Message] | None) -> bool:
    """Return True when history contains at least one non-chitchat user turn."""
    if not history:
        return False
    return any(
        msg.role == "user" and msg.content.strip() and classify_intent(msg.content) != "chitchat"
        for msg in history
    )


def _make_snippet(
    text: str,
    *,
    title: str | None = None,
    max_chars: int = 300,
) -> str:
    raw = text.strip()
    if title and "\n" in raw:
        first_line, rest = raw.split("\n", 1)
        cleaned_title = " ".join(title.split())
        cleaned_first = " ".join(first_line.split())
        if (
            cleaned_title
            and (cleaned_first == cleaned_title or cleaned_first.startswith(f"{cleaned_title} >"))
            and rest.strip()
        ):
            raw = rest.strip()

    collapsed = " ".join(raw.split())
    if len(collapsed) <= max_chars:
        return collapsed
    window = collapsed[: max_chars + 1]
    if " " in window:
        cut = window.rsplit(" ", 1)[0].strip()
    else:
        cut = collapsed[:max_chars]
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
        snippet=_make_snippet(chunk.text, title=chunk.title),
        cited=cited,
        issued_date=chunk.issued_date.isoformat() if chunk.issued_date is not None else None,
        doc_type=chunk.doc_type,
        doc_tier=chunk.doc_tier,
        freshness=compute_freshness(chunk.doc_tier, chunk.issued_date, chunk.superseded_by),
        superseded_by=chunk.superseded_by,
    )


def _build_sources(answer_text: str, prompt_chunks: list[RetrievedChunk]) -> list[Source]:
    cited_set = set(extract_cited_indices(answer_text, max_index=len(prompt_chunks)))
    return [
        _chunk_to_source(item.chunk, cited=(idx in cited_set))
        for idx, item in enumerate(prompt_chunks, start=1)
    ]


class RagPipeline:
    """End-to-end RAG orchestrator: retrieve → optional rerank → threshold → generate → cite."""

    def __init__(
        self,
        retriever: Retriever,
        llm: LLMClient,
        reranker: Reranker | None = None,
        min_score: float = 0.05,
        top_k: int = 5,
        rerank_candidates: int = 15,
        *,
        abbreviations: Mapping[str, str] | None = None,
        enable_rewrite: bool = True,
        enable_guardrails: bool = True,
        rules: GradingRules | None = None,
        max_tool_rounds: int = 3,
    ) -> None:
        if (
            isinstance(min_score, bool)
            or not isinstance(min_score, (int, float))
            or not math.isfinite(min_score)
            or not (0.0 <= min_score <= 1.0)
        ):
            raise ValueError("min_score phải nằm trong [0.0, 1.0].")
        if require_int(top_k, name="top_k") < 1:
            raise ValueError("top_k phải >= 1.")
        if require_int(rerank_candidates, name="rerank_candidates") < 1:
            raise ValueError("rerank_candidates phải >= 1.")
        if require_int(max_tool_rounds, name="max_tool_rounds") < 1:
            raise ValueError("max_tool_rounds phải >= 1.")

        self.retriever = retriever
        self.llm = llm
        self.reranker = reranker
        self.min_score = float(min_score)
        self.top_k = top_k
        self.rerank_candidates = rerank_candidates
        self.abbreviations: dict[str, str] = dict(abbreviations) if abbreviations else {}
        self.enable_rewrite = bool(enable_rewrite)
        self.enable_guardrails = bool(enable_guardrails)
        self.rules = rules
        self.max_tool_rounds = max_tool_rounds

    def _filter_safe_history(self, history: list[Message] | None) -> list[Message] | None:
        if not history or not self.enable_guardrails:
            return history
        cleaned_history: list[Message] = []
        skip_assistant_run = False
        for msg in history:
            if msg.role not in ("user", "assistant"):
                continue
            if msg.role == "user":
                if is_prompt_injection(msg.content):
                    skip_assistant_run = True
                    continue
                sanitized_u = sanitize_context(msg.content)
                if not sanitized_u:
                    skip_assistant_run = True
                    continue
                skip_assistant_run = False
                cleaned_history.append(Message(role="user", content=sanitized_u))
            elif msg.role == "assistant":
                if skip_assistant_run:
                    continue
                if is_prompt_injection(msg.content):
                    continue
                sanitized_a = sanitize_context(msg.content)
                if not sanitized_a:
                    continue
                cleaned_history.append(Message(role="assistant", content=sanitized_a))
        return cleaned_history

    def _prepare_turn(
        self,
        question: str,
        *,
        history: list[Message] | None = None,
        cohort: int | None = None,
    ) -> _PreparedTurn:
        """Execute steps 1–7 of the fixed RAG pipeline and return messages or early refusal."""
        if cohort is not None:
            require_int(cohort, name="cohort")

        cleaned = question.strip()
        if not cleaned:
            raise ValueError("Câu hỏi không được rỗng.")

        intent: Intent | None = None
        if self.enable_guardrails:
            if is_prompt_injection(cleaned):
                return _PreparedTurn(
                    early_answer=Answer(text=PROMPT_INJECTION_REPLY, sources=[], refused=True)
                )
            intent = classify_intent(cleaned)
            if intent == "personal_lookup":
                return _PreparedTurn(
                    early_answer=Answer(text=PERSONAL_LOOKUP_REPLY, sources=[], refused=True),
                    intent=intent,
                )
            if intent == "out_of_scope":
                return _PreparedTurn(
                    early_answer=Answer(text=REFUSAL_TEXT, sources=[], refused=True),
                    intent=intent,
                )
            if intent == "chitchat":
                return _PreparedTurn(
                    early_answer=Answer(text=CHITCHAT_REPLY, sources=[], refused=False),
                    intent=intent,
                )

        safe_history = self._filter_safe_history(history)
        expanded = (
            expand_abbreviations(cleaned, self.abbreviations) if self.abbreviations else cleaned
        )
        if self.enable_rewrite and _has_substantive_history(safe_history):
            try:
                retrieval_query = rewrite_query(expanded, safe_history, self.llm)
            except LLMError as exc:
                logger.warning(
                    "Query rewrite failed (status=%s); falling back to expanded query: %s",
                    exc.status_code,
                    redact_for_log(sanitize_error_detail(str(exc))),
                )
                retrieval_query = expanded
            else:
                if self.abbreviations and retrieval_query != expanded:
                    retrieval_query = expand_abbreviations(retrieval_query, self.abbreviations)
        else:
            retrieval_query = expanded

        fetch_k = max(self.rerank_candidates, self.top_k) if self.reranker else self.top_k
        retrieved = self.retriever.retrieve(retrieval_query, k=fetch_k, cohort=cohort)
        allow_calc_without_threshold = intent == "calc" and self.rules is not None
        if not retrieved:
            if not allow_calc_without_threshold:
                return _PreparedTurn(
                    early_answer=Answer(text=REFUSAL_TEXT, sources=[], refused=True),
                    intent=intent,
                )
            selected: list[RetrievedChunk] = []
        else:
            if self.reranker is not None:
                reranked = self.reranker.rerank(retrieval_query, retrieved, top_n=self.top_k)
                selected = list(reranked)[: self.top_k]
            else:
                selected = list(retrieved[: self.top_k])

            if not selected:
                if not allow_calc_without_threshold:
                    return _PreparedTurn(
                        early_answer=Answer(text=REFUSAL_TEXT, sources=[], refused=True),
                        intent=intent,
                    )
            else:
                best_score = max(
                    (item.score for item in selected if math.isfinite(item.score)),
                    default=float("-inf"),
                )
                if best_score < self.min_score and not allow_calc_without_threshold:
                    return _PreparedTurn(
                        early_answer=Answer(text=REFUSAL_TEXT, sources=[], refused=True),
                        intent=intent,
                    )

        prompt_chunks = (
            [
                RetrievedChunk(
                    chunk=replace(item.chunk, text=sanitize_context(item.chunk.text)),
                    score=item.score,
                )
                for item in selected
            ]
            if self.enable_guardrails
            else selected
        )
        messages = build_messages(cleaned, prompt_chunks, history=safe_history, cohort=cohort)
        return _PreparedTurn(
            early_answer=None,
            intent=intent,
            prompt_chunks=prompt_chunks,
            messages=messages,
        )

    def answer(
        self,
        question: str,
        history: list[Message] | None = None,
        cohort: int | None = None,
    ) -> Answer:
        """Answer a student question grounded in retrieved CTUT documents, or refuse cleanly."""
        prep = self._prepare_turn(question, history=history, cohort=cohort)
        if prep.early_answer is not None:
            return prep.early_answer

        response, tool_executions = self._generate_with_tools(prep.messages)
        answer_text = response.text.strip()
        if not answer_text:
            raise LLMError("LLM trả về phản hồi rỗng.")

        sources = _build_sources(answer_text, prep.prompt_chunks)
        return Answer(
            text=answer_text,
            sources=sources,
            refused=False,
            tool_outputs=tool_executions,
        )

    def stream_answer(
        self,
        question: str,
        history: list[Message] | None = None,
        cohort: int | None = None,
    ) -> Iterator[tuple[str, Any]]:
        """Yield ``token``, ``sources``, and final ``done`` events for one question."""
        prep = self._prepare_turn(question, history=history, cohort=cohort)
        if prep.early_answer is not None:
            yield ("token", prep.early_answer.text)
            yield ("sources", list(prep.early_answer.sources))
            yield ("done", prep.early_answer)
            return

        if self.rules is not None and (prep.intent == "calc" or not self.enable_guardrails):
            response, tool_executions = self._generate_with_tools(prep.messages)
            answer_text = response.text.strip()
            if not answer_text:
                raise LLMError("LLM trả về phản hồi rỗng.")
            sources = _build_sources(answer_text, prep.prompt_chunks)
            yield ("token", answer_text)
            yield ("sources", sources)
            yield (
                "done",
                Answer(
                    text=answer_text,
                    sources=sources,
                    refused=False,
                    tool_outputs=tool_executions,
                ),
            )
            return

        parts: list[str] = []
        pending_ws: list[str] = []
        saw_visible_text = False
        for chunk in self.llm.stream(prep.messages):
            if not chunk:
                continue
            parts.append(chunk)
            if not saw_visible_text:
                pending_ws.append(chunk)
                if chunk.strip():
                    saw_visible_text = True
                    yield ("token", "".join(pending_ws))
                    pending_ws.clear()
            else:
                yield ("token", chunk)

        answer_text = "".join(parts).strip()
        if not answer_text:
            raise LLMError("LLM trả về phản hồi rỗng.")
        sources = _build_sources(answer_text, prep.prompt_chunks)
        yield ("sources", sources)
        yield ("done", Answer(text=answer_text, sources=sources, refused=False))

    def _generate_with_tools(
        self,
        messages: list[Message],
    ) -> tuple[LLMResponse, list[ToolExecution]]:
        if self.rules is None:
            return self.llm.generate(messages), []

        conversation = list(messages)
        tool_summaries: list[str] = []
        tool_executions: list[ToolExecution] = []
        for _ in range(self.max_tool_rounds):
            response = self.llm.generate(conversation, tools=TOOL_SPECS)
            if not response.tool_calls:
                return response, tool_executions
            conversation.append(
                Message(
                    role="assistant",
                    content=response.text,
                    tool_calls=list(response.tool_calls),
                )
            )
            for call in response.tool_calls:
                tool_result = run_tool(call, self.rules)
                result_json = json.dumps(tool_result, ensure_ascii=False)
                tool_summaries.append(f"- {call.name}: {result_json}")
                safe_args = (
                    copy.deepcopy(dict(call.arguments))
                    if isinstance(call.arguments, Mapping)
                    else {}
                )
                tool_executions.append(
                    ToolExecution(
                        name=call.name,
                        arguments=safe_args,
                        output=copy.deepcopy(dict(tool_result)),
                    )
                )
                conversation.append(
                    Message(
                        role="tool",
                        content=result_json,
                        name=call.name,
                        tool_call_id=call.call_id,
                    )
                )
        # Exhausted max_tool_rounds: flatten tool outputs into plain text on a fresh final turn
        # so backends like Gemini do not reject functionCall/functionResponse without `tools`.
        summary_block = "\n".join(tool_summaries)
        final_messages = list(messages)
        synthesis_note = (
            "Kết quả đã tính từ các công cụ hệ thống (không gọi thêm công cụ):\n"
            f"{summary_block}\n"
            "Hãy tổng hợp câu trả lời cuối cùng bằng tiếng Việt dựa trên kết quả trên."
        )
        if final_messages and final_messages[-1].role == "user":
            final_messages[-1] = Message(
                role="user",
                content=f"{final_messages[-1].content}\n\n{synthesis_note}",
            )
        else:
            final_messages.append(Message(role="user", content=synthesis_note))
        return self.llm.generate(final_messages, tools=None), tool_executions
