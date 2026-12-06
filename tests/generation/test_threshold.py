from datetime import date

from ctut_rag.generation.pipeline import REFUSAL_TEXT, RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.reranker import CrossEncoderReranker
from ctut_rag.retrieval.store import RetrievedChunk


def _rc(chunk_id: str, text: str, score: float = 0.88) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=text,
            title="Quy chế CTUT",
            article="Điều 1",
            page=1,
            effective=True,
            issued_date=date(2025, 4, 3),
            source_url="https://ctuet.edu.vn/doc.pdf",
        ),
        score=score,
    )


class _SpyRetriever:
    def __init__(self, items: list[RetrievedChunk]) -> None:
        self._items = items
        self.calls: list[tuple[str, int, int | None]] = []

    def retrieve(
        self,
        query: str,
        k: int = 30,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        self.calls.append((query, k, cohort))
        return list(self._items[:k])


class _FakeCrossEncoder:
    def __init__(self, logits: list[float]) -> None:
        self._logits = logits

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        return list(self._logits[: len(pairs)])


class _SpyLLM:
    def __init__(self, reply: str = "Theo Điều 1 [1].") -> None:
        self._reply = reply
        self.calls: list[list[Message]] = []

    @property
    def model_id(self) -> str:
        return "fake/model"

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        del tools
        self.calls.append(list(messages))
        return LLMResponse(
            text=self._reply,
            tool_calls=[],
            latency_s=0.01,
            input_tokens=10,
            output_tokens=5,
            model=self.model_id,
        )

    def stream(self, messages: list[Message]):  # type: ignore[no-untyped-def]
        del messages
        yield self._reply


def test_pipeline_refuses_when_best_rerank_score_below_threshold() -> None:
    # Dense/hybrid returned high cosine/rrf, but cross-encoder says out-of-scope (logit=-4 -> 0.018)
    retriever = _SpyRetriever([_rc("c1:0", "Quy chế thi kết thúc học phần.", score=0.92)])
    reranker = CrossEncoderReranker(model=_FakeCrossEncoder(logits=[-4.0]))
    llm = _SpyLLM()
    pipeline = RagPipeline(
        retriever=retriever,
        llm=llm,
        reranker=reranker,
        min_score=0.25,
        top_k=5,
        rerank_candidates=15,
    )

    ans = pipeline.answer("Quy định chuyển đổi tín chỉ chương trình liên kết quốc tế CTUT?")
    assert ans.refused is True
    assert ans.text == REFUSAL_TEXT
    assert ans.sources == []
    assert retriever.calls == [
        ("Quy định chuyển đổi tín chỉ chương trình liên kết quốc tế CTUT?", 15, None)
    ]
    assert llm.calls == []


def test_pipeline_answers_when_best_rerank_score_meets_threshold() -> None:
    retriever = _SpyRetriever(
        [
            _rc("c1:0", "Đoạn ít liên quan.", score=0.95),
            _rc("c2:0", "Đoạn đúng học phí 621.000đ/tín chỉ.", score=0.60),
        ]
    )
    # c2 gets logit 2.0 (~0.8808 >= 0.25), promoted to #1
    reranker = CrossEncoderReranker(model=_FakeCrossEncoder(logits=[-1.5, 2.0]))
    llm = _SpyLLM(reply="Mức học phí là 621.000đ/tín chỉ [1].")
    pipeline = RagPipeline(
        retriever=retriever,
        llm=llm,
        reranker=reranker,
        min_score=0.25,
        top_k=5,
        rerank_candidates=15,
    )

    ans = pipeline.answer("Học phí CNTT là bao nhiêu?")
    assert ans.refused is False
    assert len(llm.calls) == 1
    assert ans.sources[0].doc_id == "c2"
    assert ans.sources[0].cited is True
