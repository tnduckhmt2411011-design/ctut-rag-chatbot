import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from ctut_rag.llm.base import LLMClient, LLMResponse, Message, ToolCall, ToolSpec


def _clean_call_id(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return None


def _serialize_tool_call(tc: ToolCall) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": tc.name,
        "arguments": tc.arguments,
        "thought_signature": tc.thought_signature,
    }
    if tc.call_id is not None:
        data["call_id"] = tc.call_id
    return data


def _serialize_message(msg: Message) -> dict[str, Any]:
    data: dict[str, Any] = {
        "role": msg.role,
        "content": msg.content,
        "name": msg.name,
        "tool_calls": [_serialize_tool_call(tc) for tc in msg.tool_calls],
    }
    if msg.tool_call_id is not None:
        data["tool_call_id"] = msg.tool_call_id
    return data


def _serialize_tool(spec: ToolSpec) -> dict[str, Any]:
    return {
        "name": spec.name,
        "description": spec.description,
        "parameters": spec.parameters,
    }


def _serialize_response(resp: LLMResponse) -> dict[str, Any]:
    return {
        "text": resp.text,
        "tool_calls": [_serialize_tool_call(tc) for tc in resp.tool_calls],
        "latency_s": resp.latency_s,
        "input_tokens": resp.input_tokens,
        "output_tokens": resp.output_tokens,
        "model": resp.model,
        "thinking_tokens": resp.thinking_tokens,
    }


def _deserialize_response(data: dict[str, Any]) -> LLMResponse:
    raw_calls = data.get("tool_calls") or []
    tool_calls = [
        ToolCall(
            name=str(tc["name"]),
            arguments=dict(tc.get("arguments") or {}),
            thought_signature=tc.get("thought_signature"),
            call_id=_clean_call_id(tc.get("call_id")),
        )
        for tc in raw_calls
    ]
    return LLMResponse(
        text=str(data.get("text", "")),
        tool_calls=tool_calls,
        latency_s=float(data.get("latency_s", 0.0)),
        input_tokens=data.get("input_tokens"),
        output_tokens=data.get("output_tokens"),
        model=str(data.get("model", "")),
        thinking_tokens=data.get("thinking_tokens"),
    )


class CachingLLM:
    """Persistent JSONL cache + RPM rate-limiter wrapping any ``LLMClient``."""

    def __init__(
        self,
        inner: LLMClient,
        path: Path,
        max_rpm: int | None = None,
        *,
        owns_inner: bool = False,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_rpm is not None and (
            isinstance(max_rpm, bool) or not isinstance(max_rpm, int) or max_rpm < 1
        ):
            raise ValueError("max_rpm phải là số nguyên >= 1 hoặc None.")
        self.inner = inner
        self._owns_inner = owns_inner
        self.path = Path(path)
        self.max_rpm = max_rpm
        self._clock_fn = clock_fn
        self._sleep_fn = sleep_fn
        self._lock = threading.Lock()
        self._last_request_at: float | None = None
        self._entries: dict[str, dict[str, Any]] = {}
        self.cache_hits = 0
        self.cache_misses = 0
        self._load_existing()

    @property
    def model_id(self) -> str:
        return self.inner.model_id

    def _load_existing(self) -> None:
        if not self.path.is_file():
            return
        with self.path.open("r", encoding="utf-8") as handle:
            for line_num, raw_line in enumerate(handle, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    record = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Dòng JSONL cache không hợp lệ tại {self.path}:{line_num}"
                    ) from exc
                if not isinstance(record, dict) or not isinstance(record.get("key"), str):
                    raise ValueError(f"Bản ghi cache thiếu key tại {self.path}:{line_num}")
                resp_data = record.get("response")
                if not isinstance(resp_data, dict):
                    raise ValueError(f"Bản ghi cache thiếu response tại {self.path}:{line_num}")
                self._entries[record["key"]] = resp_data

    def cache_key(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> str:
        """Compute deterministic SHA-256 cache key from model_id, messages, and tools."""
        payload: dict[str, Any] = {
            "model_id": self.inner.model_id,
            "messages": [_serialize_message(m) for m in messages],
            "tools": [_serialize_tool(t) for t in tools] if tools else [],
        }
        cache_params = getattr(self.inner, "cache_params", None)
        if isinstance(cache_params, Mapping) and cache_params:
            payload["cache_params"] = dict(cache_params)
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _wait_for_rate_limit(self) -> None:
        if self.max_rpm is None:
            return
        min_interval = 60.0 / float(self.max_rpm)
        now = self._clock_fn()
        if self._last_request_at is not None:
            elapsed = now - self._last_request_at
            if elapsed < min_interval:
                self._sleep_fn(min_interval - elapsed)
                now = self._clock_fn()
        self._last_request_at = now

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        """Return cached ``LLMResponse`` if present, otherwise call ``inner`` and persist."""
        key = self.cache_key(messages, tools)
        with self._lock:
            cached = self._entries.get(key)
            if cached is not None:
                self.cache_hits += 1
                return _deserialize_response(cached)

            self._wait_for_rate_limit()
            response = self.inner.generate(messages, tools=tools)
            serialized = _serialize_response(response)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    json.dumps({"key": key, "response": serialized}, ensure_ascii=False) + "\n"
                )
                handle.flush()
            self._entries[key] = serialized
            self.cache_misses += 1
            return response

    def stream(self, messages: list[Message]) -> Iterator[str]:
        return self.inner.stream(messages)

    def close(self) -> None:
        if not self._owns_inner:
            return
        close_fn = getattr(self.inner, "close", None)
        if callable(close_fn):
            close_fn()

    def __enter__(self) -> "CachingLLM":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
