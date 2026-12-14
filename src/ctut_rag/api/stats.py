import math
import threading
from collections import deque
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ctut_rag._validation import require_int


class StatsResponse(BaseModel):
    """Aggregate, content-free operational counters exposed via ``GET /stats``."""

    model_config = ConfigDict(extra="forbid")

    requests_total: int = 0
    refusals_total: int = 0
    llm_errors_total: int = 0
    latency_p50_s: float | None = None
    latency_p95_s: float | None = None
    feedback_up: int = 0
    feedback_down: int = 0


def _percentile(ordered: list[float], q: float) -> float | None:
    if not ordered:
        return None
    idx = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return round(ordered[idx], 4)


class StatsCollector:
    """Thread-safe aggregate metrics store containing zero user text or PII."""

    def __init__(self, *, max_latency_samples: int = 10_000) -> None:
        if require_int(max_latency_samples, name="max_latency_samples") < 1:
            raise ValueError("max_latency_samples phải là số nguyên >= 1.")
        self._lock = threading.Lock()
        self._requests_total = 0
        self._refusals_total = 0
        self._llm_errors_total = 0
        self._feedback_up = 0
        self._feedback_down = 0
        self._latencies: deque[float] = deque(maxlen=max_latency_samples)

    def _append_latency_locked(self, latency_s: float | None) -> None:
        if (
            latency_s is not None
            and not isinstance(latency_s, bool)
            and isinstance(latency_s, (int, float))
            and math.isfinite(latency_s)
        ):
            self._latencies.append(max(0.0, float(latency_s)))

    def record_chat(self, *, refused: bool, latency_s: float) -> None:
        """Record a completed chat request and its end-to-end latency."""
        with self._lock:
            self._requests_total += 1
            if refused:
                self._refusals_total += 1
            self._append_latency_locked(latency_s)

    def record_llm_error(self, *, latency_s: float | None = None) -> None:
        """Record a failed chat/stream request caused by an ``LLMError``."""
        with self._lock:
            self._requests_total += 1
            self._llm_errors_total += 1
            self._append_latency_locked(latency_s)

    def record_feedback(self, rating: Literal["up", "down"]) -> None:
        """Increment aggregate thumbs-up or thumbs-down feedback counters."""
        if rating == "up":
            with self._lock:
                self._feedback_up += 1
            return
        if rating == "down":
            with self._lock:
                self._feedback_down += 1
            return
        raise ValueError(f"rating không hợp lệ: {rating!r}")

    def snapshot(self) -> StatsResponse:
        """Return an atomic snapshot of all counters and latency percentiles."""
        with self._lock:
            ordered = sorted(self._latencies)
            return StatsResponse(
                requests_total=self._requests_total,
                refusals_total=self._refusals_total,
                llm_errors_total=self._llm_errors_total,
                latency_p50_s=_percentile(ordered, 0.50),
                latency_p95_s=_percentile(ordered, 0.95),
                feedback_up=self._feedback_up,
                feedback_down=self._feedback_down,
            )
