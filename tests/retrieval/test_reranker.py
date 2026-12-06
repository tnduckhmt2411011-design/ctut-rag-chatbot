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


def test_reranker_lifecycle_dedup_kwargs_2d_logits_and_thread_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import threading
    import time
    import types

    import numpy as np

    # 1. Close & context manager raise RuntimeError even on empty inputs
    closed_reranker = CrossEncoderReranker(model=_FakeCrossEncoder([1.0]))
    with closed_reranker:
        assert len(closed_reranker.rerank("q", [_rc("c1:0", "text")], top_n=1)) == 1
    with pytest.raises(RuntimeError, match="closed"):
        closed_reranker.rerank("", [], top_n=0)

    # 2. Dedup candidates, pass batch_size & show_progress_bar=False, accept 2D (N, 1) logits
    captured_kwargs: list[dict[str, object]] = []

    class _Kwargs2DModel:
        def predict(
            self,
            pairs: list[tuple[str, str]],
            *,
            batch_size: int = 8,
            show_progress_bar: bool = True,
        ) -> np.ndarray:
            captured_kwargs.append(
                {
                    "pairs": list(pairs),
                    "batch_size": batch_size,
                    "show_progress_bar": show_progress_bar,
                }
            )
            return np.array([[-1.0], [3.0]], dtype=np.float32)

    reranker_2d = CrossEncoderReranker(model=_Kwargs2DModel(), batch_size=4)
    ranked = reranker_2d.rerank(
        "học phí",
        [_rc("dup:0", "A"), _rc("dup:0", "A duplicate"), _rc("win:0", "B")],
        top_n=2,
    )
    assert [r.chunk.id for r in ranked] == ["win:0", "dup:0"]
    assert len(captured_kwargs) == 1
    assert len(captured_kwargs[0]["pairs"]) == 2  # type: ignore[arg-type]
    assert captured_kwargs[0]["batch_size"] == 4
    assert captured_kwargs[0]["show_progress_bar"] is False

    # 3. Length mismatch raises ValueError
    bad_reranker = CrossEncoderReranker(model=_FakeCrossEncoder([1.0]))
    with pytest.raises(ValueError, match="Reranker"):
        bad_reranker.rerank("q", [_rc("a:0", "A"), _rc("b:0", "B")], top_n=2)

    # 4. Concurrent predict() calls are serialized under _model_lock
    overlap_detected = False
    in_predict = False
    state_guard = threading.Lock()

    class _SlowModel:
        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            nonlocal overlap_detected, in_predict
            with state_guard:
                if in_predict:
                    overlap_detected = True
                in_predict = True
            time.sleep(0.05)
            with state_guard:
                in_predict = False
            return [0.5 for _ in pairs]

    shared = CrossEncoderReranker(model=_SlowModel())
    errors: list[Exception] = []

    def _worker() -> None:
        try:
            shared.rerank("q", [_rc("c1:0", "A")], top_n=1)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert errors == []
    assert overlap_detected is False

    # 5. _load_cross_encoder passes device="cpu" and activation_fn=torch.nn.Identity()
    import torch

    from ctut_rag.retrieval.reranker import _load_cross_encoder

    ce_init_calls: list[dict[str, object]] = []

    class _FakeCEClass:
        def __init__(self, model_name: str, **kwargs: object) -> None:
            ce_init_calls.append({"model_name": model_name, **kwargs})

    fake_st = types.ModuleType("sentence_transformers")
    fake_st.CrossEncoder = _FakeCEClass  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

    _load_cross_encoder("cross-encoder/test-model", max_length=256, torch_threads=4)
    assert len(ce_init_calls) == 1
    assert ce_init_calls[0]["model_name"] == "cross-encoder/test-model"
    assert ce_init_calls[0]["device"] == "cpu"
    assert ce_init_calls[0]["max_length"] == 256
    assert isinstance(ce_init_calls[0]["activation_fn"], torch.nn.Identity)
