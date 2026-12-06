import math
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ctut_rag.api.schemas import ChatRequest, ChatResponse, HealthResponse, SourceResponse
from ctut_rag.api.session import SessionStore
from ctut_rag.api.tools_router import router as tools_router
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import DenseRetriever, RagPipeline, Retriever
from ctut_rag.generation.rewrite import load_abbreviations
from ctut_rag.llm.base import LLMError, Message, make_client
from ctut_rag.retrieval.bm25 import Bm25Index
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.hybrid import HybridRetriever
from ctut_rag.retrieval.index_io import load_chunks
from ctut_rag.retrieval.reranker import CrossEncoderReranker
from ctut_rag.retrieval.store import VectorStore
from ctut_rag.tools.rules import GradingRules, load_rules

LLM_OVERLOAD_MESSAGE = "Hệ thống đang quá tải, vui lòng thử lại sau."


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


def create_app(
    pipeline: RagPipeline | None = None,
    settings: Settings | None = None,
    session_store: SessionStore | None = None,
    rules: GradingRules | None = None,
) -> FastAPI:
    """Create the FastAPI application, wiring lazy lifespan initialization when needed."""

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        if pipeline is not None:
            app_instance.state.pipeline = pipeline
            if rules is not None:
                app_instance.state.rules = rules
            elif pipeline.rules is not None:
                app_instance.state.rules = pipeline.rules
            elif getattr(app_instance.state, "rules", None) is None:
                app_instance.state.rules = load_rules()
            yield
            return

        cfg = settings or Settings()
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
            dense = DenseRetriever(embedder=embedder, store=store)
            chunks_path = cfg.index_dir / "chunks.jsonl"
            if chunks_path.is_file():
                bm25 = Bm25Index(
                    load_chunks(cfg.index_dir),
                    cache_path=cfg.index_dir / "bm25_tokens.json",
                )
            else:
                bm25 = Bm25Index()
            retriever: Retriever = (
                HybridRetriever(dense=dense, bm25=bm25) if bm25.size > 0 else dense
            )
            reranker = (
                stack.enter_context(
                    CrossEncoderReranker(
                        model_name=cfg.rerank_model,
                        torch_threads=cfg.torch_threads,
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
    if pipeline is not None:
        app_instance.state.pipeline = pipeline
    if rules is not None:
        app_instance.state.rules = rules
    elif pipeline is not None and pipeline.rules is not None:
        app_instance.state.rules = pipeline.rules

    app_instance.include_router(tools_router)

    @app_instance.exception_handler(LLMError)
    async def handle_llm_error(request: Request, exc: LLMError) -> JSONResponse:
        del request, exc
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
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app_instance.post("/chat", response_model=ChatResponse)
    def chat(
        payload: ChatRequest,
        rag_pipeline: Annotated[RagPipeline, Depends(get_pipeline)],
        store: Annotated[SessionStore, Depends(get_session_store)],
    ) -> ChatResponse:
        if payload.session_id is not None:
            loaded = store.get_if_active(payload.session_id, purge=True)
            reused_sid = payload.session_id if loaded is not None else None
            history = loaded if loaded is not None else []
        else:
            store.purge_expired()
            reused_sid = None
            history = []

        result = rag_pipeline.answer(
            payload.question,
            history=history,
            cohort=payload.cohort,
        )
        active_session_id = store.record_turn(
            reused_sid,
            [
                Message(role="user", content=payload.question),
                Message(role="assistant", content=result.text),
            ],
        )
        return ChatResponse(
            answer=result.text,
            sources=[
                SourceResponse(
                    doc_id=src.doc_id,
                    title=src.title,
                    article=src.article,
                    page=src.page,
                    source_url=src.source_url,
                    snippet=src.snippet,
                    cited=src.cited,
                )
                for src in result.sources
            ],
            refused=result.refused,
            session_id=active_session_id,
        )

    return app_instance


app = create_app()
