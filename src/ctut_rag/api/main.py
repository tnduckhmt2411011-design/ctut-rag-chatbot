from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from ctut_rag.api.schemas import ChatRequest, ChatResponse, HealthResponse, SourceResponse
from ctut_rag.config import Settings
from ctut_rag.generation.pipeline import DenseRetriever, RagPipeline
from ctut_rag.llm.base import LLMError, Message, make_client
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import VectorStore

LLM_OVERLOAD_MESSAGE = "Hệ thống đang quá tải, vui lòng thử lại sau."


def get_pipeline(request: Request) -> RagPipeline:
    """Resolve the active ``RagPipeline`` instance attached to FastAPI state."""
    pipeline = getattr(request.app.state, "pipeline", None)
    if pipeline is None:
        raise RuntimeError("RagPipeline chưa được khởi tạo trên app.state.")
    return pipeline


def create_app(
    pipeline: RagPipeline | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    """Create the FastAPI application, wiring lazy lifespan initialization when needed."""

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        if pipeline is not None:
            app_instance.state.pipeline = pipeline
            yield
            return

        cfg = settings or Settings()
        with ExitStack() as stack:
            embedder = stack.enter_context(
                Embedder(
                    model_name=cfg.embed_model,
                    cache_dir=cfg.index_dir / "embed_cache",
                )
            )
            store = stack.enter_context(VectorStore(cfg.qdrant_url))
            llm = make_client(cfg)
            close_fn = getattr(llm, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)
            retriever = DenseRetriever(embedder=embedder, store=store)
            app_instance.state.pipeline = RagPipeline(
                retriever=retriever,
                llm=llm,
                min_score=cfg.min_score,
                rerank_candidates=cfg.rerank_candidates,
            )
            yield

    app_instance = FastAPI(
        title="CTUT RAG Chatbot API",
        version="0.1.0",
        lifespan=lifespan,
    )
    if pipeline is not None:
        app_instance.state.pipeline = pipeline

    @app_instance.exception_handler(LLMError)
    async def handle_llm_error(request: Request, exc: LLMError) -> JSONResponse:
        del request, exc
        return JSONResponse(status_code=503, content={"detail": LLM_OVERLOAD_MESSAGE})

    @app_instance.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app_instance.post("/chat", response_model=ChatResponse)
    def chat(
        payload: ChatRequest,
        rag_pipeline: Annotated[RagPipeline, Depends(get_pipeline)],
    ) -> ChatResponse:
        history = [Message(role=item.role, content=item.content) for item in payload.history]
        result = rag_pipeline.answer(
            payload.question,
            history=history,
            cohort=payload.cohort,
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
        )

    return app_instance


app = create_app()
