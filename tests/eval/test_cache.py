from collections.abc import Iterator
from pathlib import Path

from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from eval.cache import CachingLLM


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
