import hmac
import ipaddress
import json
import logging
import math
import threading
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import ExitStack, asynccontextmanager
from itertools import chain
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from ctut_rag._validation import require_int
from ctut_rag.api.feedback import FeedbackRequest, FeedbackResponse, save_feedback
from ctut_rag.api.safe_logging import log_event, redact_for_log
from ctut_rag.api.schemas import ChatRequest, ChatResponse, HealthResponse, SourceResponse
from ctut_rag.api.session import SessionStore
from ctut_rag.api.stats import StatsCollector, StatsResponse
from ctut_rag.api.tools_router import router as tools_router
from ctut_rag.config import Settings
from ctut_rag.generation.guardrails import PROMPT_INJECTION_REPLY
from ctut_rag.generation.pipeline import DenseRetriever, RagPipeline, Retriever
from ctut_rag.generation.rewrite import load_abbreviations
from ctut_rag.llm.base import LLMError, Message, make_client, sanitize_error_detail
from ctut_rag.retrieval.bm25 import Bm25Index
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.hybrid import DEFAULT_YEAR_MISMATCH_WEIGHT, HybridRetriever
from ctut_rag.retrieval.index_io import load_chunks, restore_index
from ctut_rag.retrieval.reranker import (
    DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC,
    DEFAULT_RERANK_SUPERSEDED_ORDERING,
    DEFAULT_RERANK_TIER_ORDERING,
    DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
    CrossEncoderReranker,
)
from ctut_rag.retrieval.store import VectorStore
from ctut_rag.tools.rules import GradingRules, load_rules

logger = logging.getLogger(__name__)

LLM_OVERLOAD_MESSAGE = "Hệ thống đang quá tải, vui lòng thử lại sau."
RATE_LIMIT_MESSAGE = "Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau một phút."
FEEDBACK_ERROR_MESSAGE = "Không thể lưu phản hồi lúc này."


class RateLimitExceededError(Exception):
    """Raised when a client IP exceeds the sliding-window request limit."""


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client IP."""

    def __init__(
        self,
        max_requests: int = 20,
        window_seconds: float = 60.0,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10000,
    ) -> None:
        if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 1:
            raise ValueError("max_requests phải là số nguyên >= 1.")
        if (
            isinstance(window_seconds, bool)
            or not isinstance(window_seconds, (int, float))
            or not math.isfinite(window_seconds)
            or window_seconds <= 0
        ):
            raise ValueError("window_seconds phải là số thực > 0.")
        if require_int(max_keys, name="max_keys") < 1:
            raise ValueError("max_keys phải >= 1.")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a request timestamp for ``key`` and return False if quota is exceeded."""
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            if len(self._hits) >= self._max_keys and key not in self._hits:
                stale = [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._hits[k]
                if len(self._hits) >= self._max_keys:
                    oldest_key = min(
                        self._hits,
                        key=lambda k: self._hits[k][-1] if self._hits[k] else -1.0,
                    )
                    del self._hits[oldest_key]
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True


def _resolve_client_ip(request: Request, *, trust_proxy: bool) -> str:
    """Extract validated client IP, reading X-Forwarded-For ONLY when edge proxy is trusted."""
    if trust_proxy:
        # Edge proxy must overwrite/strip spoofed X-Forwarded-For before forwarding.
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            for token in forwarded.split(","):
                candidate = token.strip()
                if not candidate:
                    continue
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    continue
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def get_pipeline(request: Request) -> RagPipeline:
    """Resolve the active ``RagPipeline`` instance attached to FastAPI state."""
    pipeline = getattr(request.app.state, "pipeline", None)
    if pipeline is None:
        raise RuntimeError("RagPipeline chưa được khởi tạo trên app.state.")
    return pipeline


def get_session_store(request: Request) -> SessionStore:
    """Resolve the active ``SessionStore`` attached to FastAPI state."""
    store = getattr(request.app.state, "session_store", None)
    if store is None:
        raise RuntimeError("SessionStore chưa được khởi tạo trên app.state.")
    return store


def enforce_rate_limit(request: Request) -> None:
    """FastAPI dependency applying sliding-window rate limit per resolved client IP."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    trust_proxy = bool(getattr(request.app.state, "trust_proxy", False))
    client_ip = _resolve_client_ip(request, trust_proxy=trust_proxy)
    if not limiter.allow(client_ip):
        raise RateLimitExceededError(RATE_LIMIT_MESSAGE)


def _resolve_session_history(
    store: SessionStore,
    session_id: str | None,
) -> tuple[str | None, list[Message]]:
    if session_id is not None:
        loaded = store.get_if_active(session_id, purge=True)
        reused_sid = session_id if loaded is not None else None
        return reused_sid, (loaded if loaded is not None else [])
    store.purge_expired()
    return None, []


def _persist_chat_turn(
    store: SessionStore,
    reused_sid: str | None,
    *,
    payload: ChatRequest,
    answer_text: str,
    refused: bool,
    settings: Settings,
    log_path: Path | None,
    endpoint: str,
) -> str:
    # Never persist blocked prompt-injection text into session history so subsequent
    # turns remain isolated from attacker instructions.
    if answer_text == PROMPT_INJECTION_REPLY:
        active_session_id = reused_sid if reused_sid is not None else store.new_session()
    else:
        active_session_id = store.record_turn(
            reused_sid,
            [
                Message(role="user", content=payload.question),
                Message(role="assistant", content=answer_text),
            ],
        )
    try:
        log_event(
            {
                "endpoint": endpoint,
                "question": "[BLOCKED_INJECTION]"
                if answer_text == PROMPT_INJECTION_REPLY
                else payload.question,
                "refused": refused,
                "cohort": payload.cohort,
            },
            settings=settings,
            consent=payload.consent,
            log_path=log_path,
        )
    except OSError:
        pass
    return active_session_id


def _to_source_responses(sources: Sequence[Any]) -> list[SourceResponse]:
    return [
        SourceResponse(
            doc_id=src.doc_id,
            title=src.title,
            article=src.article,
            page=src.page,
            source_url=src.source_url,
            snippet=src.snippet,
            cited=src.cited,
            issued_date=getattr(src, "issued_date", None),
            doc_type=getattr(src, "doc_type", None),
            doc_tier=getattr(src, "doc_tier", "primary"),
            freshness=getattr(src, "freshness", "current"),
            superseded_by=getattr(src, "superseded_by", None),
        )
        for src in sources
    ]


def _sse_frame(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _log_llm_error(
    endpoint: str,
    exc: LLMError,
    *,
    settings: Settings | None = None,
) -> None:
    secrets: tuple[str | None, ...] = (
        (settings.gemini_api_key, settings.openai_compat_api_key)
        if settings is not None
        else ()
    )
    safe_detail = redact_for_log(sanitize_error_detail(str(exc), secrets=secrets))
    logger.warning(
        "LLMError on %s (status=%s): %s",
        endpoint,
        exc.status_code,
        safe_detail,
    )


def _resolve_index_chunks(request: Request) -> int:
    store = getattr(request.app.state, "vector_store", None)
    if store is not None and callable(getattr(store, "count", None)):
        return int(store.count())
    pipeline_obj = getattr(request.app.state, "pipeline", None)
    if pipeline_obj is not None:
        retriever = getattr(pipeline_obj, "retriever", None)
        for candidate in (retriever, getattr(retriever, "dense", None)):
            nested_store = getattr(candidate, "store", None)
            if nested_store is not None and callable(getattr(nested_store, "count", None)):
                return int(nested_store.count())
    return 0


def create_app(
    pipeline: RagPipeline | None = None,
    settings: Settings | None = None,
    session_store: SessionStore | None = None,
    rules: GradingRules | None = None,
    *,
    rate_limiter: RateLimiter | None = None,
    trust_proxy: bool | None = None,
    log_path: Path | None = None,
    feedback_path: Path | None = None,
    cors_origins: Sequence[str] | None = None,
    vector_store: VectorStore | None = None,
    stats_collector: StatsCollector | None = None,
) -> FastAPI:
    """Create the FastAPI application, wiring lazy lifespan initialization when needed."""
    active_settings = (
        settings
        if settings is not None
        else Settings(
            _env_file=None,
            gemini_api_key=None,
            openai_compat_api_key=None,
            log_consent=False,
            trust_proxy=False,
        )
    )
    resolved_trust_proxy = (
        trust_proxy
        if trust_proxy is not None
        else (bool(settings.trust_proxy) if settings is not None else False)
    )
    if cors_origins is not None:
        resolved_cors_origins = [o.strip().rstrip("/") for o in cors_origins if o.strip()]
    elif settings is not None:
        resolved_cors_origins = settings.cors_origin_list()
    elif pipeline is not None:
        resolved_cors_origins = active_settings.cors_origin_list()
    else:
        resolved_cors_origins = Settings().cors_origin_list()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        if pipeline is not None:
            app_instance.state.pipeline = pipeline
            if rules is not None:
                app_instance.state.rules = rules
            elif pipeline.rules is not None:
                app_instance.state.rules = pipeline.rules
            yield
            return

        cfg = settings or Settings()
        app_instance.state.runtime_settings = cfg
        app_instance.state.trust_proxy = (
            trust_proxy if trust_proxy is not None else bool(cfg.trust_proxy)
        )
        with ExitStack() as stack:
            llm = make_client(cfg)
            close_fn = getattr(llm, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)
            abbreviations = load_abbreviations()
            active_rules = rules if rules is not None else load_rules()
            embedder = stack.enter_context(
                Embedder(
                    model_name=cfg.embed_model,
                    cache_dir=cfg.index_dir / "embed_cache",
                    torch_threads=cfg.torch_threads,
                )
            )
            store = stack.enter_context(VectorStore(cfg.qdrant_url))
            app_instance.state.vector_store = store
            dense = DenseRetriever(embedder=embedder, store=store)
            chunks_path = cfg.index_dir / "chunks.jsonl"
            if chunks_path.is_file():
                restore_index(store, cfg.index_dir, embedder)
                bm25 = Bm25Index(
                    load_chunks(cfg.index_dir),
                    cache_path=cfg.index_dir / "bm25_tokens.json",
                )
            else:
                bm25 = Bm25Index()
            retriever: Retriever = (
                HybridRetriever(
                    dense=dense,
                    bm25=bm25,
                    enable_year_boost=True,
                    year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT,
                )
                if bm25.size > 0
                else dense
            )
            reranker = (
                stack.enter_context(
                    CrossEncoderReranker(
                        model_name=cfg.rerank_model,
                        torch_threads=cfg.torch_threads,
                        tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING,
                        superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING,
                        year_mismatch_ordering_weight=DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
                        enable_year_aware_ordering=True,
                        max_handbook_chunks_per_doc=DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC,
                    )
                )
                if cfg.rerank_model is not None
                else None
            )
            effective_min_score = cfg.min_score
            if reranker is None and isinstance(retriever, HybridRetriever):
                max_rrf = 2.0 / (retriever.rrf_k + 1)
                if "min_score" not in cfg.model_fields_set:
                    effective_min_score = 0.0
                elif effective_min_score > max_rrf:
                    safe_max = math.floor(max_rrf * 10000) / 10000
                    raise ValueError(
                        f"min_score={effective_min_score} vượt quá điểm RRF tối đa "
                        f"({max_rrf:.6f}) khi tắt reranker (RERANK_MODEL=none); "
                        f"hãy đặt MIN_SCORE=0.0 (hoặc <= {safe_max:.4f}) hay bật RERANK_MODEL."
                    )
            app_instance.state.rules = active_rules
            app_instance.state.pipeline = RagPipeline(
                retriever=retriever,
                llm=llm,
                reranker=reranker,
                min_score=effective_min_score,
                rerank_candidates=cfg.rerank_candidates,
                abbreviations=abbreviations,
                rules=active_rules,
            )
            try:
                yield
            finally:
                app_instance.state.pipeline = None
                app_instance.state.vector_store = vector_store
                if rules is None:
                    app_instance.state.rules = None

    app_instance = FastAPI(
        title="CTUT RAG Chatbot API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app_instance.state.session_store = (
        session_store if session_store is not None else SessionStore()
    )
    app_instance.state.rate_limiter = (
        rate_limiter
        if rate_limiter is not None
        else RateLimiter(max_requests=20, window_seconds=60.0)
    )
    app_instance.state.trust_proxy = resolved_trust_proxy
    app_instance.state.runtime_settings = active_settings
    app_instance.state.log_path = log_path
    app_instance.state.feedback_path = feedback_path
    app_instance.state.vector_store = vector_store
    app_instance.state.stats = (
        stats_collector if stats_collector is not None else StatsCollector()
    )
    if pipeline is not None:
        app_instance.state.pipeline = pipeline
    if rules is not None:
        app_instance.state.rules = rules
    elif pipeline is not None and pipeline.rules is not None:
        app_instance.state.rules = pipeline.rules

    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Admin-Token"],
    )
    app_instance.include_router(tools_router, dependencies=[Depends(enforce_rate_limit)])

    @app_instance.exception_handler(RateLimitExceededError)
    async def handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        del request, exc
        return JSONResponse(status_code=429, content={"detail": RATE_LIMIT_MESSAGE})

    @app_instance.exception_handler(LLMError)
    async def handle_llm_error(request: Request, exc: LLMError) -> JSONResponse:
        runtime_cfg: Settings | None = getattr(
            request.app.state, "runtime_settings", active_settings
        )
        _log_llm_error(request.url.path, exc, settings=runtime_cfg)
        return JSONResponse(status_code=503, content={"detail": LLM_OVERLOAD_MESSAGE})

    @app_instance.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        del request
        safe_errors = [
            {
                "type": err.get("type", "value_error"),
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "Dữ liệu không hợp lệ.")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": safe_errors})

    @app_instance.get("/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        return HealthResponse(status="ok", index_chunks=_resolve_index_chunks(request))

    @app_instance.get("/stats", response_model=StatsResponse)
    def stats(
        request: Request,
        x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
    ) -> JSONResponse:
        runtime_cfg: Settings = getattr(request.app.state, "runtime_settings", active_settings)
        expected = runtime_cfg.admin_token
        if (
            not isinstance(expected, str)
            or not expected
            or not x_admin_token
            or not hmac.compare_digest(x_admin_token.encode("utf-8"), expected.encode("utf-8"))
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Không có quyền truy cập."},
                headers={"Cache-Control": "no-store"},
            )
        collector: StatsCollector = request.app.state.stats
        return JSONResponse(
            status_code=200,
            content=collector.snapshot().model_dump(),
            headers={"Cache-Control": "no-store"},
        )

    @app_instance.post(
        "/chat",
        response_model=ChatResponse,
        dependencies=[Depends(enforce_rate_limit)],
    )
    def chat(
        payload: ChatRequest,
        request: Request,
        rag_pipeline: Annotated[RagPipeline, Depends(get_pipeline)],
        store: Annotated[SessionStore, Depends(get_session_store)],
    ) -> ChatResponse:
        collector: StatsCollector = request.app.state.stats
        reused_sid, history = _resolve_session_history(store, payload.session_id)
        t0 = time.perf_counter()
        try:
            result = rag_pipeline.answer(
                payload.question,
                history=history,
                cohort=payload.cohort,
            )
        except LLMError:
            collector.record_llm_error(latency_s=time.perf_counter() - t0)
            raise
        collector.record_chat(refused=result.refused, latency_s=time.perf_counter() - t0)
        runtime_cfg: Settings = getattr(request.app.state, "runtime_settings", active_settings)
        event_log_path: Path | None = getattr(request.app.state, "log_path", None)
        active_session_id = _persist_chat_turn(
            store,
            reused_sid,
            payload=payload,
            answer_text=result.text,
            refused=result.refused,
            settings=runtime_cfg,
            log_path=event_log_path,
            endpoint="/chat",
        )
        return ChatResponse(
            answer=result.text,
            sources=_to_source_responses(result.sources),
            refused=result.refused,
            session_id=active_session_id,
        )

    @app_instance.post(
        "/chat/stream",
        dependencies=[Depends(enforce_rate_limit)],
        response_model=None,
    )
    def chat_stream(
        payload: ChatRequest,
        request: Request,
        rag_pipeline: Annotated[RagPipeline, Depends(get_pipeline)],
        store: Annotated[SessionStore, Depends(get_session_store)],
    ) -> StreamingResponse:
        collector: StatsCollector = request.app.state.stats
        reused_sid, history = _resolve_session_history(store, payload.session_id)
        runtime_cfg: Settings = getattr(request.app.state, "runtime_settings", active_settings)
        event_log_path: Path | None = getattr(request.app.state, "log_path", None)
        t0 = time.perf_counter()
        event_iter = rag_pipeline.stream_answer(
            payload.question,
            history=history,
            cohort=payload.cohort,
        )
        try:
            first_event = next(event_iter)
        except StopIteration:
            collector.record_llm_error(latency_s=time.perf_counter() - t0)
            raise LLMError("LLM trả về phản hồi rỗng.") from None
        except LLMError:
            collector.record_llm_error(latency_s=time.perf_counter() - t0)
            raise

        def _event_generator() -> Iterator[str]:
            try:
                for event_name, event_data in chain([first_event], event_iter):
                    if event_name == "token":
                        yield _sse_frame("token", {"text": event_data})
                    elif event_name == "sources":
                        source_items = [
                            item.model_dump() for item in _to_source_responses(event_data)
                        ]
                        yield _sse_frame("sources", {"sources": source_items})
                    elif event_name == "done":
                        collector.record_chat(
                            refused=event_data.refused,
                            latency_s=time.perf_counter() - t0,
                        )
                        active_session_id = _persist_chat_turn(
                            store,
                            reused_sid,
                            payload=payload,
                            answer_text=event_data.text,
                            refused=event_data.refused,
                            settings=runtime_cfg,
                            log_path=event_log_path,
                            endpoint="/chat/stream",
                        )
                        yield _sse_frame(
                            "done",
                            {
                                "session_id": active_session_id,
                                "message_id": uuid.uuid4().hex,
                                "refused": event_data.refused,
                            },
                        )
            except LLMError as exc:
                collector.record_llm_error(latency_s=time.perf_counter() - t0)
                _log_llm_error("/chat/stream", exc, settings=runtime_cfg)
                yield _sse_frame("error", {"detail": LLM_OVERLOAD_MESSAGE})

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app_instance.post(
        "/feedback",
        response_model=FeedbackResponse,
        dependencies=[Depends(enforce_rate_limit)],
    )
    def feedback(
        payload: FeedbackRequest,
        request: Request,
    ) -> FeedbackResponse | JSONResponse:
        fb_path: Path | None = getattr(request.app.state, "feedback_path", None)
        try:
            recorded = save_feedback(payload, feedback_path=fb_path)
        except OSError:
            return JSONResponse(status_code=503, content={"detail": FEEDBACK_ERROR_MESSAGE})
        collector: StatsCollector = request.app.state.stats
        collector.record_feedback(payload.rating)
        return FeedbackResponse(recorded=recorded, message_id=payload.message_id)

    return app_instance


app = create_app()
