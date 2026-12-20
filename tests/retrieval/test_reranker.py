import math
from datetime import date

import pytest

from ctut_rag.ingest.models import Chunk, DocTier
from ctut_rag.retrieval.reranker import (
    DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC,
    DEFAULT_RERANK_SUPERSEDED_ORDERING,
    DEFAULT_RERANK_TIER_ORDERING,
    DEFAULT_RERANK_YEAR_MISMATCH_ORDERING,
    CrossEncoderReranker,
)
from ctut_rag.retrieval.store import RetrievedChunk


def _rc(
    chunk_id: str,
    text: str,
    score: float = 0.0,
    *,
    doc_tier: DocTier = "primary",
    superseded_by: str | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=text,
            title="Văn bản CTUT",
            effective=True,
            issued_date=date(2025, 4, 3),
            doc_tier=doc_tier,
            superseded_by=superseded_by,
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


def test_reranker_tier_ordering_preserves_raw_sigmoid_scores() -> None:
    assert DEFAULT_RERANK_TIER_ORDERING == {"primary": 1.0, "handbook": 0.95, "report": 0.80}
    assert DEFAULT_RERANK_SUPERSEDED_ORDERING == 0.90

    sig_10 = 1.0 / (1.0 + math.exp(-1.0))
    sig_12 = 1.0 / (1.0 + math.exp(-1.2))
    cands = [
        _rc("rep:0", "Báo cáo", doc_tier="report"),
        _rc("pri:0", "Quy chế", doc_tier="primary"),
    ]

    # Default leaves raw sigmoid ordering untouched.
    default_rr = CrossEncoderReranker(model=_FakeCrossEncoder([1.2, 1.0]))
    default_ranked = default_rr.rerank("q", cands, top_n=2)
    assert [item.chunk.id for item in default_ranked] == ["rep:0", "pri:0"]
    assert default_ranked[0].score == pytest.approx(sig_12)
    assert default_ranked[1].score == pytest.approx(sig_10)

    # Tier ordering puts primary ahead of report while keeping exact raw sigmoid scores.
    custom_weights = dict(DEFAULT_RERANK_TIER_ORDERING)
    weighted_rr = CrossEncoderReranker(
        model=_FakeCrossEncoder([1.2, 1.0]),
        tier_ordering_weights=custom_weights,
        superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING,
    )
    custom_weights["report"] = 1.0  # Mutating caller dict must not affect reranker state.
    weighted_ranked = weighted_rr.rerank("q", cands, top_n=2)
    assert [item.chunk.id for item in weighted_ranked] == ["pri:0", "rep:0"]
    assert weighted_ranked[0].score == pytest.approx(sig_10)
    assert weighted_ranked[1].score == pytest.approx(sig_12)

    # Superseded chunk is penalized; whitespace superseded_by="   " is NOT penalized.
    sup_cands = [
        _rc("old:0", "Cũ", doc_tier="primary", superseded_by="new-doc"),
        _rc("blank:0", "Không đổi", doc_tier="primary", superseded_by="   "),
        _rc("cur:0", "Mới", doc_tier="primary"),
    ]
    sup_rr = CrossEncoderReranker(
        model=_FakeCrossEncoder([1.2, 1.05, 1.0]),
        tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING,
        superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING,
    )
    sup_ranked = sup_rr.rerank("q", sup_cands, top_n=3)
    assert [item.chunk.id for item in sup_ranked] == ["blank:0", "cur:0", "old:0"]
    assert sup_ranked[0].score == pytest.approx(1.0 / (1.0 + math.exp(-1.05)))
    assert sup_ranked[1].score == pytest.approx(sig_10)
    assert sup_ranked[2].score == pytest.approx(sig_12)

    # Invalid weights rejected.
    for bad in (True, False, "0.5", float("nan"), float("inf"), 0.0, -0.1, 1.01):
        with pytest.raises(ValueError):
            CrossEncoderReranker(
                model=_FakeCrossEncoder([1.0]),
                superseded_ordering_weight=bad,  # type: ignore[arg-type]
            )
        with pytest.raises(ValueError):
            CrossEncoderReranker(
                model=_FakeCrossEncoder([1.0]),
                tier_ordering_weights={"report": bad},  # type: ignore[dict-item]
            )


def _rc_titled(
    chunk_id: str,
    title: str,
    *,
    doc_tier: DocTier = "primary",
    superseded_by: str | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk=Chunk(
            id=chunk_id,
            doc_id=chunk_id.split(":", 1)[0],
            text=f"Nội dung {chunk_id}",
            title=title,
            effective=True,
            issued_date=date(2025, 4, 3),
            doc_tier=doc_tier,
            superseded_by=superseded_by,
        ),
        score=0.0,
    )


def _logit(prob: float) -> float:
    return math.log(prob / (1.0 - prob))


def test_reranker_year_aware_ordering_preserves_raw_sigmoid_scores() -> None:
    assert DEFAULT_RERANK_YEAR_MISMATCH_ORDERING == 0.85
    assert DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC == 1

    qd425 = _rc_titled(
        "qd425:0",
        "Quyết định 425/QĐ-ĐHKTCN về mức thu học phí năm học 2026–2027 CTUT",
    )
    qd731 = _rc_titled(
        "qd731:0",
        "Quyết định 731/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 CTUT",
        superseded_by="qd425",
    )
    qd46 = _rc_titled(
        "qd46:0",
        "Quyết định 46/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 ngành KHDL",
        superseded_by="qd425",
    )
    probs = [0.99989, 0.99900, 0.99998]
    logits = [_logit(p) for p in probs]

    # Default off preserves Cụm 2 behavior
    default_rr = CrossEncoderReranker(
        model=_FakeCrossEncoder(logits),
        tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING,
        superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING,
    )
    assert default_rr.enable_year_aware_ordering is False
    assert default_rr.year_mismatch_ordering_weight == DEFAULT_RERANK_YEAR_MISMATCH_ORDERING
    assert default_rr.max_handbook_chunks_per_doc is None
    off_ranked = default_rr.rerank(
        "Mức thu học phí CTUT năm học 2025–2026",
        [qd425, qd731, qd46],
        top_n=3,
    )
    assert [r.chunk.id for r in off_ranked] == ["qd425:0", "qd46:0", "qd731:0"]

    # Single-flag activation waives superseded penalty & dampens conflicting 2026-2027
    year_rr = CrossEncoderReranker(
        model=_FakeCrossEncoder(logits),
        tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING,
        superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING,
        enable_year_aware_ordering=True,
    )
    on_ranked = year_rr.rerank(
        "Mức thu học phí CTUT năm học 2025–2026",
        [qd425, qd731, qd46],
        top_n=3,
    )
    assert [r.chunk.id for r in on_ranked] == ["qd46:0", "qd731:0", "qd425:0"]
    # Raw sigmoid scores remain untouched!
    assert on_ranked[0].score == pytest.approx(probs[2])
    assert on_ranked[1].score == pytest.approx(probs[1])
    assert on_ranked[2].score == pytest.approx(probs[0])

    # General query without academic year keeps QĐ 425 ahead
    gen_ranked = year_rr.rerank(
        "Học phí CTUT hiện nay là bao nhiêu?",
        [qd425, qd731, qd46],
        top_n=3,
    )
    assert gen_ranked[0].chunk.id == "qd425:0"


def test_reranker_handbook_cap_backfill_and_validation() -> None:
    # Mimics dev-var-02: 3 primaries + 3 consecutive Sổ tay 2026 chunks + target primary at #7
    p1 = _rc_titled("p1:0", "Quy chế CTSV")
    p2 = _rc_titled("p2:0", "Thông báo 614")
    p3 = _rc_titled("p3:0", "CTĐT QLCN")
    hb1 = _rc_titled("st26:0", "Sổ tay sinh viên 2026", doc_tier="handbook")
    hb2 = _rc_titled("st26:1", "Sổ tay sinh viên 2026", doc_tier="handbook")
    hb3 = _rc_titled("st26:2", "Sổ tay sinh viên 2026", doc_tier="handbook")
    target = _rc_titled("email:0", "Đăng ký lấy lại mật khẩu email SV")
    cands = [p1, p2, p3, hb1, hb2, hb3, target]
    probs = [0.875, 0.851, 0.597, 0.465, 0.456, 0.392, 0.301]
    logits = [_logit(p) for p in probs]

    capped = CrossEncoderReranker(
        model=_FakeCrossEncoder(logits),
        tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING,
        superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING,
        max_handbook_chunks_per_doc=1,
    )
    ranked = capped.rerank("quen mat khau email sinh vien", cands, top_n=5)
    assert [r.chunk.id for r in ranked] == ["p1:0", "p2:0", "p3:0", "st26:0", "email:0"]
    assert ranked[4].score == pytest.approx(0.301)

    # Distinct handbook docs each get 1 slot
    hb23 = _rc_titled("st23:0", "Sổ tay sinh viên 2023", doc_tier="handbook")
    distinct_rr = CrossEncoderReranker(
        model=_FakeCrossEncoder([_logit(0.9), _logit(0.8), _logit(0.7)]),
        max_handbook_chunks_per_doc=1,
    )
    distinct_res = distinct_rr.rerank("q", [hb1, hb2, hb23], top_n=2)
    assert [r.chunk.id for r in distinct_res] == ["st26:0", "st23:0"]

    # Backfill fills top_n from overflow when pool is exclusively handbook chunks
    only_hb = CrossEncoderReranker(
        model=_FakeCrossEncoder([_logit(0.9), _logit(0.8), _logit(0.7)]),
        max_handbook_chunks_per_doc=1,
    )
    backfilled = only_hb.rerank("q", [hb1, hb2, hb3], top_n=3)
    assert [r.chunk.id for r in backfilled] == ["st26:0", "st26:1", "st26:2"]

    for bad_flag in (1, 0, "true", None):
        with pytest.raises(ValueError):
            CrossEncoderReranker(
                model=_FakeCrossEncoder([1.0]),
                enable_year_aware_ordering=bad_flag,  # type: ignore[arg-type]
            )
    for bad_w in (0.0, -0.1, 1.01, True, float("nan")):
        with pytest.raises(ValueError):
            CrossEncoderReranker(
                model=_FakeCrossEncoder([1.0]),
                year_mismatch_ordering_weight=bad_w,  # type: ignore[arg-type]
            )
    for bad_cap in (0, -1, True, False, "1"):
        with pytest.raises(ValueError):
            CrossEncoderReranker(
                model=_FakeCrossEncoder([1.0]),
                max_handbook_chunks_per_doc=bad_cap,  # type: ignore[arg-type]
            )
