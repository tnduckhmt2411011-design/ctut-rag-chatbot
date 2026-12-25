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
from datetime import datetime, timedelta, timezone
from itertools import chain
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from ctut_rag._validation import require_int
from ctut_rag.api.feedback import (
    FeedbackRequest,
    FeedbackResponse,
    build_redacted_feedback_row,
    save_feedback_row,
)
from ctut_rag.api.safe_logging import log_event, redact_for_log
from ctut_rag.api.schemas import ChatRequest, ChatResponse, HealthResponse, SourceResponse
from ctut_rag.api.session import SessionStore
from ctut_rag.api.stats import StatsCollector, StatsResponse
from ctut_rag.api.tools_router import router as tools_router
from ctut_rag.config import Settings
from ctut_rag.deploy.hf_storage import (
    FeedbackBatchSyncer,
    bootstrap_index_from_hf,
    ensure_private_dataset,
)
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
DAILY_LIMIT_MESSAGE = (
    "Hệ thống đã đạt giới hạn lượt hỏi đáp trong ngày. "
    "Vui lòng quay lại vào ngày mai hoặc dùng công cụ Tính GPA & Học bổng."
)
FEEDBACK_ERROR_MESSAGE = "Không thể lưu phản hồi lúc này."


class RateLimitExceededError(Exception):
    """Raised when a client IP exceeds the sliding-window request limit."""


class DailyLimitExceededError(Exception):
    """Raised when the global daily chat quota is exhausted."""

    def __init__(self, detail: str, retry_after_s: int) -> None:
        super().__init__(detail)
        self.detail = detail
        self.retry_after_s = max(1, int(retry_after_s))


class DailyChatLimiter:
    """Thread-safe global daily chat quota counter resetting at midnight UTC+offset."""

    def __init__(
        self,
        max_requests: int = 400,
        *,
        tz_offset_hours: int = 7,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 0:
            raise ValueError("max_requests phải là số nguyên >= 0.")
        self.max_requests = max_requests
        self._tz = timezone(timedelta(hours=tz_offset_hours))
        self._now_fn = now_fn
        self._lock = threading.Lock()
        self._date_str: str = self._current_local_now().date().isoformat()
        self._used: int = 0

    def _current_local_now(self) -> datetime:
        if self._now_fn is not None:
            raw = self._now_fn()
            if raw.tzinfo is None:
                return raw.replace(tzinfo=self._tz)
            return raw.astimezone(self._tz)
        return datetime.now(self._tz)

    def _rollover_locked(self, now_local: datetime) -> None:
        today_str = now_local.date().isoformat()
        if today_str != self._date_str:
            self._date_str = today_str
            self._used = 0

    def allow(self) -> tuple[bool, int]:
        """Consume one daily chat slot or return ``(False, retry_after_s)``."""
        if self.max_requests == 0:
            return True, 0
        with self._lock:
            now_local = self._current_local_now()
            self._rollover_locked(now_local)
            if self._used >= self.max_requests:
                next_midnight = datetime(
                    now_local.year,
                    now_local.month,
                    now_local.day,
                    tzinfo=self._tz,
                ) + timedelta(days=1)
                retry_after_s = max(1, math.ceil((next_midnight - now_local).total_seconds()))
                return False, retry_after_s
            self._used += 1
            return True, 0

    def snapshot(self) -> dict[str, int | str]:
        """Return content-free daily usage counters, rolling over when day changes."""
        with self._lock:
            now_local = self._current_local_now()
            self._rollover_locked(now_local)
            return {
                "daily_chat_used": self._used,
                "daily_chat_limit": self.max_requests,
                "daily_chat_date": self._date_str,
            }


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


def _resolve_client_ip(
    request: Request,
    *,
    trust_proxy: bool,
    trusted_proxy_hops: int = 0,
) -> str:
    """Extract validated client IP, folding all X-Forwarded-For headers when proxy is trusted."""
    if trust_proxy:
        # Fold all X-Forwarded-For header occurrences per RFC 9110 §5.3 so duplicate headers
        # cannot hide the proxy-appended client IP behind a spoofed leftmost entry.
        raw_values = request.headers.getlist("x-forwarded-for")
        forwarded = ",".join(raw_values)
        if forwarded:
            valid_ips: list[str] = []
            for token in forwarded.split(","):
                candidate = token.strip()
                if not candidate:
                    continue
                try:
                    valid_ips.append(str(ipaddress.ip_address(candidate)))
                except ValueError:
                    continue
            if valid_ips:
                if trusted_proxy_hops >= 1 and len(valid_ips) >= trusted_proxy_hops:
                    return valid_ips[-trusted_proxy_hops]
                return valid_ips[0]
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
    trusted_proxy_hops = int(getattr(request.app.state, "trusted_proxy_hops", 0))
    client_ip = _resolve_client_ip(
        request,
        trust_proxy=trust_proxy,
        trusted_proxy_hops=trusted_proxy_hops,
    )
    if not limiter.allow(client_ip):
        raise RateLimitExceededError(RATE_LIMIT_MESSAGE)


def enforce_daily_chat_limit(request: Request) -> None:
    """FastAPI dependency enforcing the global daily chat cap AFTER per-IP throttling."""
    daily_limiter: DailyChatLimiter | None = getattr(
        request.app.state, "daily_chat_limiter", None
    )
    if daily_limiter is None:
        return
    allowed, retry_after_s = daily_limiter.allow()
    if not allowed:
        raise DailyLimitExceededError(DAILY_LIMIT_MESSAGE, retry_after_s=retry_after_s)


def _verify_admin_token(
    request: Request,
    x_admin_token: str | None,
    fallback_settings: Settings,
) -> bool:
    runtime_cfg: Settings = getattr(request.app.state, "runtime_settings", fallback_settings)
    expected = runtime_cfg.admin_token
    return bool(
        isinstance(expected, str)
        and expected
        and x_admin_token
        and hmac.compare_digest(x_admin_token.encode("utf-8"), expected.encode("utf-8"))
    )


def _unauthorized_admin_response() -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": "Không có quyền truy cập."},
        headers={"Cache-Control": "no-store"},
    )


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
        (settings.gemini_api_key, settings.openai_compat_api_key, settings.hf_token)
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
    daily_chat_limiter: DailyChatLimiter | None = None,
    trust_proxy: bool | None = None,
    trusted_proxy_hops: int | None = None,
    log_path: Path | None = None,
    feedback_path: Path | None = None,
    feedback_syncer: FeedbackBatchSyncer | None = None,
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
            hf_token=None,
            hf_dataset_repo=None,
            log_consent=False,
            trust_proxy=False,
        )
    )
    resolved_trust_proxy = (
        trust_proxy
        if trust_proxy is not None
        else (bool(settings.trust_proxy) if settings is not None else False)
    )
    resolved_trusted_proxy_hops = (
        trusted_proxy_hops
        if trusted_proxy_hops is not None
        else (int(settings.trusted_proxy_hops) if settings is not None else 0)
    )
    resolved_rpm = int(settings.rate_limit_rpm) if settings is not None else 20
    resolved_daily_limit = int(settings.daily_chat_limit) if settings is not None else 400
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
        app_instance.state.trusted_proxy_hops = (
            trusted_proxy_hops
            if trusted_proxy_hops is not None
            else int(cfg.trusted_proxy_hops)
        )
        if rate_limiter is None:
            app_instance.state.rate_limiter = RateLimiter(
                max_requests=int(cfg.rate_limit_rpm),
                window_seconds=60.0,
            )
        if daily_chat_limiter is None:
            app_instance.state.daily_chat_limiter = DailyChatLimiter(
                max_requests=int(cfg.daily_chat_limit),
            )
        with ExitStack() as stack:
            if cfg.hf_dataset_repo and not cfg.hf_token:
                raise ValueError("Thiếu HF_TOKEN khi cấu hình HF_DATASET_REPO.")
            llm = make_client(cfg)
            close_fn = getattr(llm, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)
            abbreviations = load_abbreviations()
            active_rules = rules if rules is not None else load_rules()
            if cfg.hf_dataset_repo and cfg.hf_token and feedback_syncer is None:
                ensure_private_dataset(cfg.hf_dataset_repo, token=cfg.hf_token)
                bootstrap_index_from_hf(
                    cfg.index_dir,
                    repo_id=cfg.hf_dataset_repo,
                    token=cfg.hf_token,
                    prefix=cfg.hf_index_prefix,
                    verify_private=False,
                )
                syncer = FeedbackBatchSyncer(
                    repo_id=cfg.hf_dataset_repo,
                    token=cfg.hf_token,
                    prefix=cfg.hf_feedback_prefix,
                    flush_interval_s=cfg.feedback_flush_interval_s,
                    batch_size=cfg.feedback_flush_batch_size,
                )
                app_instance.state.feedback_syncer = syncer
                stack.callback(syncer.close)
                stack.callback(lambda: setattr(app_instance.state, "feedback_syncer", None))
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
            if cfg.warmup_models_on_startup:
                embedder.warmup()
                if reranker is not None:
                    reranker.warmup()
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
        else RateLimiter(max_requests=resolved_rpm, window_seconds=60.0)
    )
    app_instance.state.daily_chat_limiter = (
        daily_chat_limiter
        if daily_chat_limiter is not None
        else DailyChatLimiter(max_requests=resolved_daily_limit)
    )
    app_instance.state.trust_proxy = resolved_trust_proxy
    app_instance.state.trusted_proxy_hops = resolved_trusted_proxy_hops
    app_instance.state.runtime_settings = active_settings
    app_instance.state.log_path = log_path
    app_instance.state.feedback_path = feedback_path
    app_instance.state.feedback_syncer = feedback_syncer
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
        expose_headers=["Retry-After"],
    )
    app_instance.include_router(tools_router, dependencies=[Depends(enforce_rate_limit)])

    @app_instance.exception_handler(RateLimitExceededError)
    async def handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        del request, exc
        return JSONResponse(status_code=429, content={"detail": RATE_LIMIT_MESSAGE})

    @app_instance.exception_handler(DailyLimitExceededError)
    async def handle_daily_limit(request: Request, exc: DailyLimitExceededError) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=429,
            content={"detail": exc.detail},
            headers={"Retry-After": str(exc.retry_after_s)},
        )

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

    @app_instance.get("/")
    def root() -> dict[str, str]:
        return {"status": "ok", "service": "ctut-rag-api"}

    @app_instance.get("/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        return HealthResponse(status="ok", index_chunks=_resolve_index_chunks(request))

    @app_instance.get("/stats", response_model=StatsResponse)
    def stats(
        request: Request,
        x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
    ) -> JSONResponse:
        if not _verify_admin_token(request, x_admin_token, active_settings):
            return _unauthorized_admin_response()
        collector: StatsCollector = request.app.state.stats
        return JSONResponse(
            status_code=200,
            content=collector.snapshot().model_dump(),
            headers={"Cache-Control": "no-store"},
        )

    @app_instance.get("/admin/status")
    def admin_status(
        request: Request,
        x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
    ) -> JSONResponse:
        if not _verify_admin_token(request, x_admin_token, active_settings):
            return _unauthorized_admin_response()
        daily_limiter: DailyChatLimiter = request.app.state.daily_chat_limiter
        daily_info = daily_limiter.snapshot()
        syncer = getattr(request.app.state, "feedback_syncer", None)
        if syncer is not None:
            sync_info = syncer.status()
        else:
            sync_info = {
                "feedback_sync_enabled": False,
                "feedback_pending_count": 0,
                "feedback_flushed_total": 0,
                "feedback_last_flush_utc": None,
                "feedback_last_error": None,
            }
        return JSONResponse(
            status_code=200,
            content={**daily_info, **sync_info},
            headers={"Cache-Control": "no-store"},
        )

    @app_instance.post("/admin/flush-feedback")
    def admin_flush_feedback(
        request: Request,
        x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
    ) -> JSONResponse:
        if not _verify_admin_token(request, x_admin_token, active_settings):
            return _unauthorized_admin_response()
        syncer = getattr(request.app.state, "feedback_syncer", None)
        if syncer is None:
            return JSONResponse(
                status_code=200,
                content={
                    "enabled": False,
                    "flushed_count": 0,
                    "pending_count": 0,
                    "last_error": None,
                },
                headers={"Cache-Control": "no-store"},
            )
        ok, flushed_count = syncer.flush_now(force=True)
        info = syncer.status()
        return JSONResponse(
            status_code=200 if ok else 503,
            content={
                "enabled": True,
                "flushed_count": flushed_count,
                "pending_count": info["feedback_pending_count"],
                "last_error": info["feedback_last_error"],
            },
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
        enforce_daily_chat_limit(request)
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
        enforce_daily_chat_limit(request)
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
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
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
        recorded = False
        if payload.consent is True:
            row = build_redacted_feedback_row(payload)
            try:
                save_feedback_row(row, feedback_path=fb_path)
            except OSError:
                return JSONResponse(status_code=503, content={"detail": FEEDBACK_ERROR_MESSAGE})
            recorded = True
            syncer = getattr(request.app.state, "feedback_syncer", None)
            if syncer is not None:
                syncer.enqueue(row)
        collector: StatsCollector = request.app.state.stats
        collector.record_feedback(payload.rating)
        return FeedbackResponse(recorded=recorded, message_id=payload.message_id)

    return app_instance


app = create_app()
