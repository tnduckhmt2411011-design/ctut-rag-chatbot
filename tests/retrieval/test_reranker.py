import math
from datetime import date

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.reranker import CrossEncoderReranker
from ctut_rag.retrieval.store import RetrievedChunk


def _rc(chunk_id: str, text: str, score: float = 0.0) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=text,
            title="Văn bản CTUT",
            effective=True,
            issued_date=date(2025, 4, 3),
        ),
        score=score,
    )


class _FakeCrossEncoder:
    def __init__(self, logits: list[float]) -> None:
        self._logits = logits
        self.calls: list[list[tuple[str, str]]] = []

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        self.calls.append(list(pairs))
        return list(self._logits[: len(pairs)])


def test_reranker_reorders_by_model_score() -> None:
    cands = [
        _rc("c1:0", "Đoạn một ít liên quan", score=0.9),
        _rc("c2:0", "Đoạn hai khớp chính xác học phí CNTT", score=0.1),
        _rc("c3:0", "Đoạn ba liên quan vừa", score=0.5),
    ]
    fake_ce = _FakeCrossEncoder(logits=[-2.0, 4.0, 0.5])
    reranker = CrossEncoderReranker(model=fake_ce)

    ranked = reranker.rerank("học phí CNTT?", cands, top_n=2)
    assert [item.chunk.id for item in ranked] == ["c2:0", "c3:0"]
    assert fake_ce.calls == [
        [
            ("học phí CNTT?", "Đoạn một ít liên quan"),
            ("học phí CNTT?", "Đoạn hai khớp chính xác học phí CNTT"),
            ("học phí CNTT?", "Đoạn ba liên quan vừa"),
        ]
    ]
    # Exact single sigmoid on raw logit 4.0 (no double-sigmoid distortion)
    assert ranked[0].score == pytest.approx(1.0 / (1.0 + math.exp(-4.0)))


def test_reranker_scores_are_in_unit_interval() -> None:
    logits = [-1000.0, -5.0, 0.0, 5.0, 1000.0, float("nan")]
    cands = [_rc(f"c{i}:0", f"Đoạn {i}") for i in range(len(logits))]
    reranker = CrossEncoderReranker(model=_FakeCrossEncoder(logits))

    ranked = reranker.rerank("câu hỏi?", cands, top_n=len(logits))
    assert len(ranked) == len(logits)
    for item in ranked:
        assert math.isfinite(item.score)
        assert 0.0 <= item.score <= 1.0
    zero_logit = next(item for item in ranked if item.chunk.id == "c2:0")
    assert zero_logit.score == pytest.approx(0.5)


def test_reranker_handles_empty_and_invalid_inputs_and_lazy_init(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded: list[str] = []

    def _forbid_cross_encoder(*args: object, **kwargs: object) -> object:
        loaded.append("called")
        raise AssertionError("Should not load CrossEncoder before first rerank()")

    monkeypatch.setattr(
        "ctut_rag.retrieval.reranker._load_cross_encoder",
        _forbid_cross_encoder,
    )
    reranker = CrossEncoderReranker(model_name="BAAI/bge-reranker-v2-m3")
    assert loaded == []
    assert reranker.rerank("   ", [_rc("c1:0", "x")], top_n=5) == []
    assert reranker.rerank("học phí?", [], top_n=5) == []
    assert reranker.rerank("học phí?", [_rc("c1:0", "x")], top_n=0) == []
    assert loaded == []

    with pytest.raises(ValueError):
        reranker.rerank("học phí?", [_rc("c1:0", "x")], top_n=True)  # type: ignore[arg-type]
