import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from ctut_rag.config import Settings
from ctut_rag.llm import (
    LLMClient,
    LLMError,
    LLMResponse,
    Message,
    OpenAICompatibleClient,
    ToolCall,
    ToolSpec,
    make_client,
)
from ctut_rag.llm.openai_compat import _ThinkTagStreamFilter

SHARED_TOOL_SCHEMA = {
    "type": "object",
    "properties": {
        "courses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "credits": {"type": "integer"},
                    "score10": {"type": "number"},
                },
                "required": ["credits", "score10"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["courses"],
    "additionalProperties": False,
}


class _FailingByteStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes], error: Exception | None = None) -> None:
        self._chunks = chunks
        self._error = error

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks
        if self._error is not None:
            raise self._error


def _ok_json_response(content: str | None = "OK") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "qwen4-35b-a3b-ud-iq4_xs",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        },
    )


def test_openai_compat_url_normalization_and_headers() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _ok_json_response("Xin chào")

    transport = httpx.MockTransport(handler)
    cases = [
        ("https://demo.trycloudflare.com", "https://demo.trycloudflare.com/v1/chat/completions"),
        (
            "https://demo.trycloudflare.com/v1/",
            "https://demo.trycloudflare.com/v1/chat/completions",
        ),
        (
            "https://custom.example/v1beta/openai/chat/completions",
            "https://custom.example/v1beta/openai/chat/completions",
        ),
    ]

    for idx, (base_url, expected_url) in enumerate(cases):
        key = "sk-test-token" if idx == 0 else None
        with OpenAICompatibleClient(
            base_url=base_url,
            api_key=key,
            transport=transport,
        ) as client:
            assert isinstance(client, LLMClient)
            assert client.model_id == "openai_compat/qwen4-35b-a3b-ud-iq4_xs"
            assert client.cache_params == {"temperature": 0.2, "max_tokens": 1536}
            resp = client.generate([Message(role="user", content="Chào")])
            assert resp.text == "Xin chào"

        req = captured[-1]
        assert str(req.url) == expected_url
        if key is not None:
            assert req.headers.get("Authorization") == f"Bearer {key}"
        else:
            assert "authorization" not in {k.lower() for k in req.headers.keys()}

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        temperature=None,
        max_tokens=None,
        transport=transport,
    ) as no_param_client:
        assert no_param_client.cache_params == {}
        no_param_client.generate([Message(role="user", content="Chào")])

    # Validation guards on numeric parameters and blank model
    with pytest.raises(ValueError):
        OpenAICompatibleClient(base_url="https://demo.trycloudflare.com", model="   ")
    with pytest.raises(ValueError):
        OpenAICompatibleClient(base_url="https://demo.trycloudflare.com", max_retries=-1)
    with pytest.raises(ValueError):
        OpenAICompatibleClient(
            base_url="https://demo.trycloudflare.com", backoff_base_s=float("nan")
        )
    with pytest.raises(ValueError):
        OpenAICompatibleClient(
            base_url="https://demo.trycloudflare.com", max_retry_delay_s=float("inf")
        )


def test_openai_compat_rejects_url_credentials_disables_redirects_and_redacts_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "sk-SUPER-SECRET-TOKEN-999"

    for bad_url in [
        "https://user:pass@demo.trycloudflare.com",
        "https://demo.trycloudflare.com/v1?api_key=abc",
        "https://demo.trycloudflare.com/v1#frag",
    ]:
        with pytest.raises(ValueError):
            OpenAICompatibleClient(base_url=bad_url)

    # Non-loopback HTTP with api_key logs warning WITHOUT leaking the key
    with caplog.at_level(logging.WARNING, logger="ctut_rag.llm.openai_compat"):
        caplog.clear()
        with OpenAICompatibleClient(
            base_url="http://remote.example:8080",
            api_key=secret,
            transport=httpx.MockTransport(lambda req: _ok_json_response()),
        ):
            pass
        assert any(rec.levelno >= logging.WARNING for rec in caplog.records)
        combined = " ".join(rec.getMessage() for rec in caplog.records)
        assert secret not in combined

        for loopback_url in [
            "http://127.0.0.1:8080",
            "http://localhost:8080",
            "http://[::1]:8080",
            "https://remote.example",
        ]:
            caplog.clear()
            with OpenAICompatibleClient(
                base_url=loopback_url,
                api_key=secret,
                transport=httpx.MockTransport(lambda req: _ok_json_response()),
            ):
                pass
            assert caplog.records == []

    # HTTP 302 must NOT follow redirects to a second host
    seen_urls: list[str] = []

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            302,
            headers={"Location": "https://evil.example/v1/chat/completions"},
            text="redirecting",
        )

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        api_key=secret,
        transport=httpx.MockTransport(redirect_handler),
    ) as redirect_client:
        assert redirect_client._client.follow_redirects is False
        with pytest.raises(LLMError) as exc_info:
            redirect_client.generate([Message(role="user", content="Hi")])
    assert exc_info.value.status_code == 302
    assert seen_urls == ["https://demo.trycloudflare.com/v1/chat/completions"]

    # HTTP error redacts api_key and Bearer token and drops __cause__
    def http_err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error": {"message": f"bad auth Bearer other-tok key={secret}"}},
        )

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        api_key=secret,
        transport=httpx.MockTransport(http_err_handler),
    ) as err_client:
        with pytest.raises(LLMError) as http_exc:
            err_client.generate([Message(role="user", content="Hi")])
    assert http_exc.value.status_code == 401
    assert secret not in str(http_exc.value)
    assert "other-tok" not in str(http_exc.value)
    assert "[REDACTED]" in str(http_exc.value)
    assert http_exc.value.__cause__ is None

    # httpx.ConnectError redacts api_key and Bearer token and drops __cause__
    def conn_err_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            f"failed Authorization: Bearer raw-bearer-tok secret={secret}",
            request=request,
        )

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        api_key=secret,
        sleep_fn=lambda _: None,
        transport=httpx.MockTransport(conn_err_handler),
    ) as conn_client:
        with pytest.raises(LLMError) as conn_exc:
            conn_client.generate([Message(role="user", content="Hi")])
    assert secret not in str(conn_exc.value)
    assert "raw-bearer-tok" not in str(conn_exc.value)
    assert "[REDACTED]" in str(conn_exc.value)
    assert conn_exc.value.__cause__ is None


def test_openai_compat_generate_text_usage_null_content_and_think_strip() -> None:
    responses = [
        # 1: null content + reasoning fields ignored + non-dict usage ignored
        httpx.Response(
            200,
            json={
                "model": "qwen-actual",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "reasoning_content": "suy luận ẩn",
                            "reasoning": "suy luận khác",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": "not-a-dict",
            },
        ),
        # 2: inline <think>...</think> stripped + reasoning_tokens parsed
        httpx.Response(
            200,
            json={
                "model": "qwen-actual",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "<think>nội bộ</think>\n\nTrả lời [1].",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 25,
                    "completion_tokens_details": {"reasoning_tokens": 14},
                },
            },
        ),
        # 3: unclosed <think> truncated + bool reasoning_tokens ignored
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "<think>chưa đóng xong",
                        },
                        "finish_reason": "length",
                    }
                ],
                "usage": {
                    "prompt_tokens": True,
                    "completion_tokens": 10,
                    "completion_tokens_details": {"reasoning_tokens": True},
                },
            },
        ),
        # 4: stray closing </think> stripped
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "</think>\n\nNội dung sạch.",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        ),
        # 5: blocking finish_reason with whitespace & uppercase
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "blocked"},
                        "finish_reason": " CONTENT_FILTER ",
                    }
                ]
            },
        ),
        # 6: blocking finish_reason="error"
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "err"},
                        "finish_reason": "error",
                    }
                ]
            },
        ),
    ]
    idx = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal idx
        resp = responses[idx]
        idx += 1
        return resp

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        r1 = client.generate([Message(role="user", content="Q1")])
        assert isinstance(r1, LLMResponse)
        assert r1.text == ""
        assert r1.tool_calls == []
        assert r1.model == "qwen-actual"
        assert r1.input_tokens is None
        assert r1.output_tokens is None
        assert r1.thinking_tokens is None

        r2 = client.generate([Message(role="user", content="Q2")])
        assert r2.text == "Trả lời [1]."
        assert r2.input_tokens == 100
        assert r2.output_tokens == 25
        assert r2.thinking_tokens == 14

        r3 = client.generate([Message(role="user", content="Q3")])
        assert r3.text == ""
        assert r3.tool_calls == []
        assert r3.input_tokens is None
        assert r3.output_tokens == 10
        assert r3.thinking_tokens is None

        r4 = client.generate([Message(role="user", content="Q4")])
        assert r4.text == "Nội dung sạch."

        with pytest.raises(LLMError, match="content_filter"):
            client.generate([Message(role="user", content="Q5")])

        with pytest.raises(LLMError, match="error"):
            client.generate([Message(role="user", content="Q6")])


def test_openai_compat_tool_call_id_collision_orphan_and_flattening() -> None:
    captured_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        call_idx = len(captured_bodies)
        if call_idx == 1:
            # arguments as JSON string, dict, None, and empty string
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "compute_gpa",
                                            "arguments": '{"courses": []}',
                                        },
                                    },
                                    {
                                        "type": "function",
                                        "function": {
                                            "name": "dict_tool",
                                            "arguments": {"k": 1},
                                        },
                                    },
                                    {
                                        "type": "function",
                                        "function": {"name": "null_tool", "arguments": None},
                                    },
                                    {
                                        "type": "function",
                                        "function": {"name": "empty_tool", "arguments": ""},
                                    },
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
            )
        if call_idx in (2, 3, 4):
            return _ok_json_response("Xong")
        if call_idx == 5:
            # invalid JSON arguments
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "bad_1",
                                        "function": {"name": "f", "arguments": "{bad-json"},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        # list arguments
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "bad_2",
                                    "function": {"name": "f", "arguments": [1, 2]},
                                }
                            ],
                        }
                    }
                ]
            },
        )

    tool = ToolSpec(name="compute_gpa", description="Tính GPA", parameters=SHARED_TOOL_SCHEMA)
    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        first = client.generate([Message(role="user", content="Tính")], tools=[tool])
        assert [(tc.name, tc.arguments, tc.call_id) for tc in first.tool_calls] == [
            ("compute_gpa", {"courses": []}, "call_1"),
            ("dict_tool", {"k": 1}, None),
            ("null_tool", {}, None),
            ("empty_tool", {}, None),
        ]

        # Multi-turn conversation with real call_id="call_1" in turn 2 while turn 1 misses id
        # AND turn 1 mixes real call_id="call_1" + missing id -> zero collisions across turns.
        client.generate(
            [
                Message(role="user", content="Vòng 1"),
                Message(
                    role="assistant",
                    content="",
                    tool_calls=[
                        ToolCall(name="missing_first", arguments={"a": 1}, call_id=None),
                        ToolCall(name="real_second", arguments={"b": 2}, call_id="call_1"),
                    ],
                ),
                Message(role="tool", content='{"r": 1}', name="missing_first"),
                Message(role="tool", content='{"r": 2}', name="real_second"),
                Message(
                    role="assistant",
                    content="",
                    tool_calls=[
                        ToolCall(name="later_missing", arguments={"c": 3}, call_id=None),
                        ToolCall(name="later_real", arguments={"d": 4}, call_id="call_2"),
                    ],
                ),
                Message(role="tool", content='{"r": 3}', name="later_missing"),
                Message(role="tool", content='{"r": 4}', name="later_real"),
            ],
            tools=[tool],
        )

        # Verify no collisions, null content on assistant tool_calls, FIFO matching
        msgs = captured_bodies[1]["messages"]
        a1 = msgs[1]
        a2 = msgs[4]
        assert a1["content"] is None
        assert a2["content"] is None
        all_ids = [tc["id"] for tc in a1["tool_calls"]] + [tc["id"] for tc in a2["tool_calls"]]
        assert len(all_ids) == len(set(all_ids)) == 4
        assert a1["tool_calls"][1]["id"] == "call_1"
        assert a2["tool_calls"][1]["id"] == "call_2"
        assert msgs[2]["tool_call_id"] == a1["tool_calls"][0]["id"]
        assert msgs[3]["tool_call_id"] == "call_1"
        assert msgs[5]["tool_call_id"] == a2["tool_calls"][0]["id"]
        assert msgs[6]["tool_call_id"] == "call_2"

        # Flattening with tools=None and tools=[]
        for omitted_tools in (None, []):
            client.generate(
                [
                    Message(role="user", content="Tính GPA"),
                    Message(
                        role="assistant",
                        content="",
                        tool_calls=[
                            ToolCall(name="compute_gpa", arguments={"x": 1}, call_id="call_1")
                        ],
                    ),
                    Message(role="tool", content='{"gpa4": 3.8}', name="compute_gpa"),
                ],
                tools=omitted_tools,
            )
            flat_body = captured_bodies[-1]
            assert "tools" not in flat_body
            for m in flat_body["messages"]:
                assert m["role"] != "tool"
                assert "tool_calls" not in m
            joined = " ".join(m["content"] for m in flat_body["messages"])
            assert "compute_gpa" in joined
            assert "3.8" in joined

        # Orphan role="tool" raises LLMError
        with pytest.raises(LLMError):
            client.generate(
                [
                    Message(role="user", content="Hi"),
                    Message(role="tool", content='{"r": 1}', name="compute_gpa"),
                ],
                tools=[tool],
            )

        # Invalid JSON arguments and list arguments raise LLMError
        with pytest.raises(LLMError):
            client.generate([Message(role="user", content="Bad JSON")], tools=[tool])
        with pytest.raises(LLMError):
            client.generate([Message(role="user", content="List args")], tools=[tool])


def test_openai_compat_stream_sse_usage_only_inline_error_and_truncation() -> None:
    sse_ok = (
        ": ping\n\n"
        'data:{"choices":[{"delta":{"content":"Xin "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":null}}]}\n\n'
        'data: {"choices":[{"delta":\n'
        'data: {"content":"chào."},"finish_reason":"stop"}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":4}}\n\n'
        "data:[DONE]\n\n"
    )
    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=sse_ok.encode("utf-8"))
        ),
    ) as client:
        assert list(client.stream([Message(role="user", content="Chào")])) == ["Xin ", "chào."]

    # finish_reason="stop" without [DONE] still completes cleanly
    sse_stop_only = (
        'data: {"choices":[{"delta":{"content":"Hoàn tất."},"finish_reason":"stop"}]}\n\n'
    )
    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=sse_stop_only.encode("utf-8"))
        ),
    ) as client:
        assert list(client.stream([Message(role="user", content="Chào")])) == ["Hoàn tất."]

    # Inline error checked BEFORE choices -> LLMError (secret redacted)
    secret = "sk-SSE-SECRET-123"
    sse_inline_err = (
        f'data: {{"error":{{"message":"boom {secret}"}},"choices":[]}}\n\n'
    )
    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        api_key=secret,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=sse_inline_err.encode("utf-8"))
        ),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Chào")]))
    assert secret not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)

    # finish_reason="content_filter" raises LLMError
    sse_blocked = 'data: {"choices":[{"delta":{},"finish_reason":"content_filter"}]}\n\n'
    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=sse_blocked.encode("utf-8"))
        ),
    ) as client:
        with pytest.raises(LLMError, match="content_filter"):
            list(client.stream([Message(role="user", content="Chào")]))

    # Missing both [DONE] and valid finish_reason -> LLMError (truncated)
    sse_truncated = 'data: {"choices":[{"delta":{"content":"Đang dở"}}]}\n\n'
    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=sse_truncated.encode("utf-8"))
        ),
    ) as client:
        with pytest.raises(LLMError):
            list(client.stream([Message(role="user", content="Chào")]))


def test_openai_compat_stream_think_filter_edge_cases_and_retry_reset() -> None:
    def run_filter(chunks: list[str]) -> str:
        flt = _ThinkTagStreamFilter(strip_thinking=True)
        out = [flt.feed(c) for c in chunks]
        out.append(flt.finish())
        return "".join(out)

    assert run_filter(["GPA < 2.0"]) == "GPA < 2.0"
    assert run_filter(["<table"]) == "<table"
    assert run_filter(["GPA < t"]) == "GPA < t"
    assert run_filter(["GPA <t"]) == "GPA <t"
    assert run_filter(["<think>3.2 < 3.6</think>\n\nTheo Điều 9"]) == "Theo Điều 9"
    # 1-character-at-a-time SSE splitting across open and close tags
    one_char = list("<think>3.2 < 3.6</think>\n\nTheo Điều 9")
    assert run_filter(one_char) == "Theo Điều 9"
    assert run_filter(["</think>\n\nTheo Điều 9"]) == "Theo Điều 9"
    assert run_filter(["<think>chỉ suy luận</think>"]) == ""
    assert run_filter(["<think>chưa đóng"]) == ""

    # Verify 1-char streaming over SSE yields clean output and no stray whitespace for think-only
    def sse_from_chars(text: str) -> bytes:
        frames = [
            f"data: {json.dumps({'choices': [{'delta': {'content': ch}}]})}\n\n"
            for ch in text
        ]
        frames.append("data: [DONE]\n\n")
        return "".join(frames).encode("utf-8")

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, content=sse_from_chars("<think>3.2 < 3.6</think>\n\nTheo Điều 9")
            )
        ),
    ) as client:
        assert "".join(client.stream([Message(role="user", content="Q")])) == "Theo Điều 9"

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, content=sse_from_chars("<think>chỉ suy luận</think>")
            )
        ),
    ) as client:
        assert list(client.stream([Message(role="user", content="Q")])) == []

    # Transport failure mid-unclosed <think> on attempt 1 (nothing yielded yet) ->
    # attempt 2 must use a fresh _ThinkTagStreamFilter and emit clean output.
    attempts = 0
    sleeps: list[float] = []
    partial_think = (
        b'data: {"choices":[{"delta":{"content":"<think>suy lu\xe1\xba\xadn d\xe1\xbb\x9f"}}]}\n\n'
    )
    ok_stream = (
        b'data: {"choices":[{"delta":{"content":"K\xe1\xba\xbft qu\xe1\xba\xa3 '
        b'\xc4\x91\xc3\xbang [1]."},"finish_reason":"stop"}]}\n\n'
        b"data: [DONE]\n\n"
    )

    def retry_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                200,
                stream=_FailingByteStream(
                    [partial_think],
                    error=httpx.RemoteProtocolError("tunnel dropped", request=request),
                ),
            )
        return httpx.Response(200, content=ok_stream)

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        max_retries=2,
        backoff_base_s=0.5,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(retry_handler),
    ) as client:
        result = list(client.stream([Message(role="user", content="Q")]))

    assert attempts == 2
    assert sleeps == [0.5]
    assert "".join(result) == "Kết quả đúng [1]."


def test_openai_compat_retry_policy_skips_524_and_honors_retry_after() -> None:
    # Retryable HTTP status codes: 429, 502, 503, 504
    for status in (429, 502, 503, 504):
        attempts = 0
        sleeps: list[float] = []

        def status_handler(request: httpx.Request, code: int = status) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return httpx.Response(code, text="transient")
            return _ok_json_response(f"ok-{code}")

        with OpenAICompatibleClient(
            base_url="https://demo.trycloudflare.com",
            max_retries=2,
            backoff_base_s=1.0,
            sleep_fn=sleeps.append,
            transport=httpx.MockTransport(status_handler),
        ) as client:
            resp = client.generate([Message(role="user", content="Hi")])
        assert resp.text == f"ok-{status}"
        assert attempts == 2
        assert sleeps == [1.0]

    # Retryable transport errors: TimeoutException, NetworkError, RemoteProtocolError
    for exc_cls in (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
        attempts = 0
        sleeps = []

        def exc_handler(
            request: httpx.Request, cls: type[httpx.HTTPError] = exc_cls
        ) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise cls("transient transport", request=request)
            return _ok_json_response("recovered")

        with OpenAICompatibleClient(
            base_url="https://demo.trycloudflare.com",
            max_retries=2,
            backoff_base_s=0.5,
            sleep_fn=sleeps.append,
            transport=httpx.MockTransport(exc_handler),
        ) as client:
            assert client.generate([Message(role="user", content="Hi")]).text == "recovered"
        assert attempts == 2
        assert sleeps == [0.5]

    # HTTP 524 must NOT be retried (exactly 1 request, status_code=524)
    attempts_524 = 0
    sleeps_524: list[float] = []

    def handler_524(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_524
        attempts_524 += 1
        return httpx.Response(524, text="cloudflare timeout")

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        max_retries=2,
        sleep_fn=sleeps_524.append,
        transport=httpx.MockTransport(handler_524),
    ) as client:
        with pytest.raises(LLMError) as exc_524:
            client.generate([Message(role="user", content="Hi")])
    assert exc_524.value.status_code == 524
    assert attempts_524 == 1
    assert sleeps_524 == []

    # Also verify HTTP 524 is not retried on stream()
    stream_524 = 0

    def stream_524_handler(request: httpx.Request) -> httpx.Response:
        nonlocal stream_524
        stream_524 += 1
        return httpx.Response(524, text="cloudflare timeout")

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        max_retries=2,
        sleep_fn=sleeps_524.append,
        transport=httpx.MockTransport(stream_524_handler),
    ) as client:
        with pytest.raises(LLMError) as exc_s524:
            list(client.stream([Message(role="user", content="Hi")]))
    assert exc_s524.value.status_code == 524
    assert stream_524 == 1

    # Retry-After numeric seconds & HTTP-date within max_retry_delay_s=30.0
    ra_attempts = 0
    ra_sleeps: list[float] = []

    def ra_handler(request: httpx.Request) -> httpx.Response:
        nonlocal ra_attempts
        ra_attempts += 1
        if ra_attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "1.5"}, text="wait")
        if ra_attempts == 2:
            past = format_datetime(datetime.now(UTC) - timedelta(seconds=5), usegmt=True)
            return httpx.Response(503, headers={"Retry-After": past}, text="wait")
        return _ok_json_response("ok-ra")

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        max_retries=2,
        max_retry_delay_s=30.0,
        sleep_fn=ra_sleeps.append,
        transport=httpx.MockTransport(ra_handler),
    ) as client:
        assert client.generate([Message(role="user", content="Hi")]).text == "ok-ra"
    assert ra_attempts == 3
    assert ra_sleeps == [1.5, 0.0]

    # Retry-After exceeding max_retry_delay_s=30.0 fails immediately without sleeping
    cap_attempts = 0
    cap_sleeps: list[float] = []

    def cap_handler(request: httpx.Request) -> httpx.Response:
        nonlocal cap_attempts
        cap_attempts += 1
        return httpx.Response(429, headers={"Retry-After": "31"}, text="too long")

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        max_retries=2,
        max_retry_delay_s=30.0,
        sleep_fn=cap_sleeps.append,
        transport=httpx.MockTransport(cap_handler),
    ) as client:
        with pytest.raises(LLMError) as cap_exc:
            client.generate([Message(role="user", content="Hi")])
    assert cap_exc.value.status_code == 429
    assert cap_attempts == 1
    assert cap_sleeps == []


def test_make_client_openai_compat_and_missing_config_fail_fast() -> None:
    cfg = Settings(
        _env_file=None,
        llm_backend="openai_compat",
        openai_compat_url="https://demo.trycloudflare.com",
        openai_compat_api_key="sk-cfg-key",
        openai_compat_model="custom-qwen",
        openai_compat_temperature=0.4,
        openai_compat_max_tokens=512,
        openai_compat_timeout=60.0,
    )
    client = make_client(cfg, backend="openai_compat")
    try:
        assert isinstance(client, OpenAICompatibleClient)
        assert isinstance(client, LLMClient)
        assert client.model_id == "openai_compat/custom-qwen"
        assert client.cache_params == {"temperature": 0.4, "max_tokens": 512}
    finally:
        client.close()

    missing_url_cfg = Settings(
        _env_file=None,
        llm_backend="openai_compat",
        openai_compat_url=None,
    )
    with pytest.raises(LLMError):
        make_client(missing_url_cfg, backend="openai_compat")

    blank_model_cfg = Settings.model_construct(
        llm_backend="openai_compat",
        openai_compat_url="https://demo.trycloudflare.com",
        openai_compat_api_key=None,
        openai_compat_model="   ",
        openai_compat_temperature=0.2,
        openai_compat_max_tokens=1536,
        openai_compat_timeout=95.0,
    )
    with pytest.raises(LLMError):
        make_client(blank_model_cfg, backend="openai_compat")


def test_openai_compat_stream_524_body_read_error_not_retried() -> None:
    attempts = 0
    sleeps: list[float] = []
    secret = "sk-524-body-secret"

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            524,
            stream=_FailingByteStream(
                [b"partial"],
                error=httpx.RemoteProtocolError(f"body drop {secret}", request=request),
            ),
        )

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        api_key=secret,
        max_retries=2,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Hi")]))

    assert attempts == 1
    assert sleeps == []
    assert exc_info.value.status_code == 524
    assert secret not in str(exc_info.value)


def test_openai_compat_rejects_non_int_max_retries() -> None:
    with pytest.raises(ValueError):
        OpenAICompatibleClient(
            base_url="https://demo.trycloudflare.com",
            max_retries=1.5,  # type: ignore[arg-type]
        )


def test_openai_compat_stream_rejects_302_redirect_without_following() -> None:
    requested_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.url.host)
        if request.url.host == "demo.trycloudflare.com":
            return httpx.Response(
                302,
                headers={"Location": "https://attacker.example/v1/chat/completions"},
            )
        return httpx.Response(200, content=b"data: [DONE]\n\n")

    with OpenAICompatibleClient(
        base_url="https://demo.trycloudflare.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Hi")]))

    assert exc_info.value.status_code == 302
    assert requested_hosts == ["demo.trycloudflare.com"]
