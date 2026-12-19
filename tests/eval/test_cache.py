import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ctut_rag.llm.base import LLMResponse, Message, ToolCall, ToolSpec
from eval.cache import CachingLLM, _deserialize_response, _serialize_response


class RecordingLLM:
    def __init__(self, model_name: str = "fake/model-v1") -> None:
        self._model_name = model_name
        self.calls: list[tuple[list[Message], list[ToolSpec] | None]] = []

    @property
    def model_id(self) -> str:
        return self._model_name

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        self.calls.append((list(messages), tools))
        return LLMResponse(
            text=f"reply:{len(self.calls)}:{messages[-1].content}",
            tool_calls=[],
            latency_s=0.02,
            input_tokens=12,
            output_tokens=6,
            model=self._model_name,
            thinking_tokens=3,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        del messages
        yield "stream"


def test_cached_llm_skips_repeat_calls(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache.jsonl"
    inner = RecordingLLM("gemini/gemini-3-flash-preview")
    cached = CachingLLM(inner, cache_path)
    msgs = [Message(role="user", content="Học bổng KKHT xét mấy lần?")]

    first = cached.generate(msgs)
    second = cached.generate(msgs)

    assert len(inner.calls) == 1
    assert first.text == second.text
    assert cached.cache_misses == 1
    assert cached.cache_hits == 1

    # Reload từ đĩa ở tiến trình/phiên bản mới cũng phải hit cache
    inner_reloaded = RecordingLLM("gemini/gemini-3-flash-preview")
    reloaded = CachingLLM(inner_reloaded, cache_path)
    third = reloaded.generate(msgs)

    assert len(inner_reloaded.calls) == 0
    assert third.text == first.text
    assert third.thinking_tokens == 3
    assert reloaded.cache_hits == 1


def test_cached_llm_key_depends_on_model_and_messages(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache.jsonl"
    llm_a = RecordingLLM("gemini/model-a")
    cached_a = CachingLLM(llm_a, cache_path)
    msg_1 = [Message(role="user", content="Câu hỏi 1")]
    msg_2 = [Message(role="user", content="Câu hỏi 2")]
    tool_1 = [ToolSpec(name="compute_gpa", description="GPA", parameters={"type": "object"})]

    r1 = cached_a.generate(msg_1)
    r2 = cached_a.generate(msg_2)
    r3 = cached_a.generate(msg_1, tools=tool_1)
    assert len(llm_a.calls) == 3
    assert r1.text != r2.text
    assert r1.text != r3.text

    # Khác model_id trên cùng file cache phải là cache miss
    llm_b = RecordingLLM("gemini/model-b")
    cached_b = CachingLLM(llm_b, cache_path)
    r_b = cached_b.generate(msg_1)
    assert len(llm_b.calls) == 1
    assert r_b.model == "gemini/model-b"


def test_cached_llm_rate_limits_only_cache_misses(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache.jsonl"
    inner = RecordingLLM("gemini/model-rate")
    now = [100.0]
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    cached = CachingLLM(
        inner,
        cache_path,
        max_rpm=12,  # 5.0 giây / request
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
    )
    msg_a = [Message(role="user", content="A")]
    msg_b = [Message(role="user", content="B")]

    cached.generate(msg_a)  # miss 1 -> không ngủ
    cached.generate(msg_a)  # hit -> không ngủ
    now[0] += 1.0
    cached.generate(msg_b)  # miss 2 sau 1s -> ngủ ~4s

    assert len(inner.calls) == 2
    assert len(sleeps) == 1
    assert sleeps[0] == 4.0


def test_cached_llm_rejects_malformed_jsonl_and_preserves_caller_client_lifecycle(
    tmp_path: Path,
) -> None:
    import pytest

    class ClosableLLM(RecordingLLM):
        def __init__(self) -> None:
            super().__init__("gemini/closable")
            self.closed = False

        def close(self) -> None:
            self.closed = True

    caller_owned = ClosableLLM()
    cache_ok = tmp_path / "ok.jsonl"
    with CachingLLM(caller_owned, cache_ok):
        pass
    assert caller_owned.closed is False

    self_owned = ClosableLLM()
    with CachingLLM(self_owned, cache_ok, owns_inner=True):
        pass
    assert self_owned.closed is True

    bad_cache = tmp_path / "bad.jsonl"
    bad_cache.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match="JSONL"):
        CachingLLM(caller_owned, bad_cache)


def test_cache_key_backward_compatible_and_sensitive_to_cache_params(tmp_path: Path) -> None:
    class ParamLLM(RecordingLLM):
        def __init__(self, model_name: str, cache_params: Any) -> None:
            super().__init__(model_name)
            self.cache_params = cache_params

    baseline = CachingLLM(RecordingLLM("gemini/m"), tmp_path / "base.jsonl")
    user_msg = [Message(role="user", content="Hi")]
    expected_digest = hashlib.sha256(
        json.dumps(
            {
                "model_id": "gemini/m",
                "messages": [{"role": "user", "content": "Hi", "name": None, "tool_calls": []}],
                "tools": [],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert baseline.cache_key(user_msg) == expected_digest

    # None or empty dict cache_params must preserve exact backward-compatible key
    none_params = CachingLLM(ParamLLM("gemini/m", None), tmp_path / "none.jsonl")
    empty_params = CachingLLM(ParamLLM("gemini/m", {}), tmp_path / "empty.jsonl")
    assert none_params.cache_key(user_msg) == expected_digest
    assert empty_params.cache_key(user_msg) == expected_digest

    # Key changes when ToolCall.call_id or Message.tool_call_id is set
    tc_plain = [
        Message(role="assistant", content="", tool_calls=[ToolCall(name="f", arguments={"a": 1})])
    ]
    tc_with_id = [
        Message(
            role="assistant",
            content="",
            tool_calls=[ToolCall(name="f", arguments={"a": 1}, call_id="call_1")],
        )
    ]
    assert baseline.cache_key(tc_plain) != baseline.cache_key(tc_with_id)

    tool_plain = [Message(role="tool", content="{}", name="f")]
    tool_with_id = [Message(role="tool", content="{}", name="f", tool_call_id="call_1")]
    assert baseline.cache_key(tool_plain) != baseline.cache_key(tool_with_id)

    # Key changes when inner.cache_params differs
    params_a = CachingLLM(
        ParamLLM("openai_compat/qwen", {"temperature": 0.2, "max_tokens": 1536}),
        tmp_path / "pa.jsonl",
    )
    params_b = CachingLLM(
        ParamLLM("openai_compat/qwen", {"temperature": 0.0, "max_tokens": 64}),
        tmp_path / "pb.jsonl",
    )
    assert params_a.cache_key(user_msg) != params_b.cache_key(user_msg)

    # Round-trip _serialize_response / _deserialize_response for call_id
    resp_with_ws_id = LLMResponse(
        text="",
        tool_calls=[ToolCall(name="f", arguments={"a": 1}, call_id=" call_9 ")],
        latency_s=0.1,
        input_tokens=10,
        output_tokens=5,
        model="m",
    )
    ser_ws = _serialize_response(resp_with_ws_id)
    assert ser_ws["tool_calls"][0]["call_id"] == " call_9 "
    assert _deserialize_response(ser_ws).tool_calls[0].call_id == "call_9"

    resp_no_id = LLMResponse(
        text="",
        tool_calls=[ToolCall(name="f", arguments={"a": 1}, call_id=None)],
        latency_s=0.1,
        input_tokens=10,
        output_tokens=5,
        model="m",
    )
    ser_no_id = _serialize_response(resp_no_id)
    assert "call_id" not in ser_no_id["tool_calls"][0]
    assert _deserialize_response(ser_no_id).tool_calls[0].call_id is None

    for raw_bad in ["", "   ", 123]:
        deser = _deserialize_response(
            {"tool_calls": [{"name": "f", "arguments": {}, "call_id": raw_bad}]}
        )
        assert deser.tool_calls[0].call_id is None
