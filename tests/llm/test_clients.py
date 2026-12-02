import json

import httpx
import pytest

from ctut_rag.config import Settings
from ctut_rag.llm import (
    GeminiClient,
    LLMClient,
    LLMError,
    LLMResponse,
    Message,
    OllamaClient,
    ToolCall,
    ToolSpec,
    make_client,
)


def test_gemini_maps_messages_and_returns_text() -> None:
    captured: list[tuple[httpx.Request, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request, json.loads(request.content.decode("utf-8"))))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "internal thinking", "thought": True},
                                {"text": "Câu trả lời "},
                                {"text": "[1]."},
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 120,
                    "candidatesTokenCount": 18,
                    "totalTokenCount": 138,
                },
            },
        )

    transport = httpx.MockTransport(handler)
    with GeminiClient(
        api_key="secret-gemini-key",
        model="gemini-2.5-flash",
        transport=transport,
    ) as client:
        assert client.model_id == "gemini/gemini-2.5-flash"
        resp = client.generate(
            [
                Message(role="system", content="Chỉ dùng ngữ cảnh."),
                Message(role="user", content="Học phí là bao nhiêu?"),
                Message(role="assistant", content="Bạn thuộc khóa nào?"),
                Message(role="user", content="Khóa 2024."),
            ]
        )

    assert isinstance(resp, LLMResponse)
    assert resp.text == "Câu trả lời [1]."
    assert resp.tool_calls == []
    assert resp.input_tokens == 120
    assert resp.output_tokens == 18
    assert resp.model == "gemini-2.5-flash"
    assert resp.latency_s >= 0.0

    req, body = captured[0]
    assert req.url.path.endswith("/v1beta/models/gemini-2.5-flash:generateContent")
    assert "key" not in req.url.params
    assert req.headers.get("x-goog-api-key") == "secret-gemini-key"
    assert body["systemInstruction"] == {"parts": [{"text": "Chỉ dùng ngữ cảnh."}]}
    assert [turn["role"] for turn in body["contents"]] == ["user", "model", "user"]
    assert body["contents"][0]["parts"] == [{"text": "Học phí là bao nhiêu?"}]
    assert body["contents"][1]["parts"] == [{"text": "Bạn thuộc khóa nào?"}]
    assert body["contents"][2]["parts"] == [{"text": "Khóa 2024."}]


def test_gemini_parses_tool_call() -> None:
    captured_bodies: list[dict] = []
    turn_index = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn_index
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        turn_index += 1
        if turn_index == 1:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "compute_gpa",
                                            "args": {"courses": [{"credits": 3, "score10": 8.5}]},
                                        },
                                        "thoughtSignature": "sig-abc",
                                    }
                                ],
                            }
                        }
                    ],
                    "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 20},
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "GPA của bạn là 3.5."}],
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 12},
            },
        )

    tool = ToolSpec(
        name="compute_gpa",
        description="Tính GPA hệ 4",
        parameters={
            "type": "OBJECT",
            "properties": {"courses": {"type": "ARRAY"}},
            "required": ["courses"],
        },
    )

    with GeminiClient(api_key="test-key", transport=httpx.MockTransport(handler)) as client:
        first_resp = client.generate(
            [Message(role="user", content="Tính GPA giúp tôi")],
            tools=[tool],
        )
        assert first_resp.text == ""
        assert first_resp.tool_calls == [
            ToolCall(
                name="compute_gpa",
                arguments={"courses": [{"credits": 3, "score10": 8.5}]},
                thought_signature="sig-abc",
            )
        ]

        second_resp = client.generate(
            [
                Message(role="user", content="Tính GPA giúp tôi"),
                Message(role="assistant", content="", tool_calls=first_resp.tool_calls),
                Message(role="tool", content='{"gpa4": 3.5}', name="compute_gpa"),
                Message(role="tool", content="raw text result", name="compute_gpa"),
            ],
            tools=[tool],
        )

    assert second_resp.text == "GPA của bạn là 3.5."
    assert captured_bodies[0]["tools"] == [
        {
            "functionDeclarations": [
                {
                    "name": "compute_gpa",
                    "description": "Tính GPA hệ 4",
                    "parameters": tool.parameters,
                }
            ]
        }
    ]
    second_contents = captured_bodies[1]["contents"]
    assert second_contents[1] == {
        "role": "model",
        "parts": [
            {
                "functionCall": {
                    "name": "compute_gpa",
                    "args": {"courses": [{"credits": 3, "score10": 8.5}]},
                },
                "thoughtSignature": "sig-abc",
            }
        ],
    }
    assert second_contents[2] == {
        "role": "function",
        "parts": [{"functionResponse": {"name": "compute_gpa", "response": {"gpa4": 3.5}}}],
    }
    assert second_contents[3] == {
        "role": "function",
        "parts": [
            {
                "functionResponse": {
                    "name": "compute_gpa",
                    "response": {"result": "raw text result"},
                }
            }
        ],
    }


def test_ollama_maps_messages_and_returns_text() -> None:
    captured: list[tuple[httpx.Request, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request, json.loads(request.content.decode("utf-8"))))
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:7b-instruct",
                "message": {"role": "assistant", "content": "Xin chào"},
                "done": True,
                "prompt_eval_count": 85,
                "eval_count": 12,
            },
        )

    with OllamaClient(
        base_url="http://localhost:11434/",
        model="qwen2.5:7b-instruct",
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.model_id == "ollama/qwen2.5:7b-instruct"
        resp = client.generate(
            [
                Message(role="system", content="Hệ thống CTUT"),
                Message(role="user", content="Chào bạn"),
                Message(role="assistant", content="Chào sinh viên"),
                Message(role="user", content="Hỏi quy chế"),
            ]
        )

    assert resp.text == "Xin chào"
    assert resp.tool_calls == []
    assert resp.input_tokens == 85
    assert resp.output_tokens == 12
    assert resp.model == "qwen2.5:7b-instruct"
    assert resp.latency_s >= 0.0

    req, body = captured[0]
    assert str(req.url) == "http://localhost:11434/api/chat"
    assert body["model"] == "qwen2.5:7b-instruct"
    assert body["stream"] is False
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]


def test_ollama_parses_tool_calls_from_chat_response() -> None:
    captured_bodies: list[dict] = []
    call_num = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_num
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        call_num += 1
        if call_num == 1:
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5:7b-instruct",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "compute_gpa",
                                    "arguments": {"courses": [{"credits": 3, "score10": 9.0}]},
                                }
                            },
                            {
                                "function": {
                                    "name": "check_scholarship",
                                    "arguments": '{"gpa4": 3.8, "conduct_score": 90}',
                                }
                            },
                        ],
                    },
                    "done": True,
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:7b-instruct",
                "message": {"role": "assistant", "content": "Bạn đủ điều kiện."},
                "done": True,
            },
        )

    tool = ToolSpec(
        name="compute_gpa",
        description="Tính GPA",
        parameters={"type": "object", "properties": {"courses": {"type": "array"}}},
    )

    with OllamaClient(transport=httpx.MockTransport(handler)) as client:
        first_resp = client.generate([Message(role="user", content="Tính GPA và học bổng")], [tool])
        assert first_resp.tool_calls == [
            ToolCall(name="compute_gpa", arguments={"courses": [{"credits": 3, "score10": 9.0}]}),
            ToolCall(
                name="check_scholarship",
                arguments={"gpa4": 3.8, "conduct_score": 90},
            ),
        ]

        second_resp = client.generate(
            [
                Message(role="user", content="Tính GPA và học bổng"),
                Message(role="assistant", content="", tool_calls=first_resp.tool_calls[:1]),
                Message(role="tool", content='{"gpa4": 3.8}', name="compute_gpa"),
            ],
            tools=[tool],
        )

    assert second_resp.text == "Bạn đủ điều kiện."
    assert captured_bodies[0]["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "compute_gpa",
                "description": "Tính GPA",
                "parameters": {"type": "object", "properties": {"courses": {"type": "array"}}},
            },
        }
    ]
    assert captured_bodies[1]["messages"][1] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "function": {
                    "name": "compute_gpa",
                    "arguments": {"courses": [{"credits": 3, "score10": 9.0}]},
                }
            }
        ],
    }
    assert captured_bodies[1]["messages"][2] == {
        "role": "tool",
        "content": '{"gpa4": 3.8}',
        "tool_name": "compute_gpa",
    }


def test_make_client_selects_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BACKEND", raising=False)

    settings_ollama = Settings(_env_file=None, llm_backend="ollama")
    ollama_client = make_client(settings_ollama)
    assert isinstance(ollama_client, OllamaClient)
    assert isinstance(ollama_client, LLMClient)
    ollama_client.close()

    settings_gemini = Settings(_env_file=None, llm_backend="gemini", gemini_api_key="key-123")
    gemini_client = make_client(settings_gemini)
    assert isinstance(gemini_client, GeminiClient)
    assert isinstance(gemini_client, LLMClient)
    gemini_client.close()

    override_to_ollama = make_client(settings_gemini, backend="ollama")
    assert isinstance(override_to_ollama, OllamaClient)
    override_to_ollama.close()

    override_to_gemini = make_client(
        Settings(_env_file=None, llm_backend="ollama", gemini_api_key="key-xyz"),
        backend="gemini",
    )
    assert isinstance(override_to_gemini, GeminiClient)
    override_to_gemini.close()

    no_key_settings = Settings(_env_file=None, llm_backend="gemini", gemini_api_key=None)
    with pytest.raises(LLMError):
        make_client(no_key_settings)

    with pytest.raises(ValueError):
        make_client(settings_gemini, backend="openai")


@pytest.mark.parametrize("backend", ["gemini", "ollama"])
def test_client_raises_llm_error_on_http_500(backend: str) -> None:
    secret_key = "SUPER-SECRET-KEY-DO-NOT-LEAK"
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(500, text="internal server failure")

    transport = httpx.MockTransport(handler)
    client: LLMClient
    if backend == "gemini":
        client = GeminiClient(api_key=secret_key, transport=transport)
    else:
        client = OllamaClient(transport=transport)

    with pytest.raises(LLMError) as exc_info:
        client.generate([Message(role="user", content="Xin chào")])

    assert attempts == 1
    assert exc_info.value.status_code == 500
    assert secret_key not in str(exc_info.value)


def test_gemini_429_retries_then_raises_llm_error() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}})

    with GeminiClient(
        api_key="secret-key",
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            client.generate([Message(role="user", content="Thử lại")])

    assert exc_info.value.status_code == 429
    assert attempts == 3
    assert sleeps == [1.0, 2.0]


def test_gemini_503_retries_then_raises_llm_error() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(503, json={"error": {"message": "High demand"}})

    with GeminiClient(
        api_key="secret-key",
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            client.generate([Message(role="user", content="Thử lại 503")])

    assert exc_info.value.status_code == 503
    assert attempts == 3
    assert sleeps == [1.0, 2.0]


def test_gemini_429_succeeds_on_retry_and_respects_retry_after() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.25"}, text="slow down")
        if attempts == 2:
            return httpx.Response(429, text="still busy")
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"role": "model", "parts": [{"text": "Thành công"}]}}]
            },
        )

    with GeminiClient(
        api_key="secret-key",
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler),
    ) as client:
        resp = client.generate([Message(role="user", content="Xin chào")])

    assert attempts == 3
    assert sleeps == [0.25, 2.0]
    assert resp.text == "Thành công"


def test_gemini_stream_yields_text_chunks_and_skips_thoughts() -> None:
    captured: list[httpx.Request] = []
    sse_payload = (
        'data: {"candidates":[{"content":{"parts":[{"text":"suy nghĩ","thought":true}]}}]}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"Xin "}]}}]}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"chào "},\n'
        'data: {"text":"CTUT."}]}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, content=sse_payload.encode("utf-8"))

    with GeminiClient(api_key="secret-key", transport=httpx.MockTransport(handler)) as client:
        chunks = list(client.stream([Message(role="user", content="Chào")]))

    assert chunks == ["Xin ", "chào ", "CTUT."]
    assert captured[0].url.path.endswith("/v1beta/models/gemini-flash-latest:streamGenerateContent")
    assert captured[0].url.params.get("alt") == "sse"
    assert "key" not in captured[0].url.params


def test_gemini_stream_retries_429_and_raises_on_http_error() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler_ok(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, text="rate limit")
        return httpx.Response(
            200,
            content=b'data: {"candidates":[{"content":{"parts":[{"text":"OK"}]}}]}\n\n',
        )

    with GeminiClient(
        api_key="secret-key",
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler_ok),
    ) as client:
        assert list(client.stream([Message(role="user", content="Hi")])) == ["OK"]
    assert sleeps == [1.0]

    def handler_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    with GeminiClient(api_key="secret-key", transport=httpx.MockTransport(handler_500)) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Hi")]))
    assert exc_info.value.status_code == 500


def test_ollama_stream_yields_ndjson_chunks_until_done() -> None:
    ndjson = (
        '{"model":"qwen2.5:7b-instruct","message":{"role":"assistant","content":"Xin "},'
        '"done":false}\n'
        '{"model":"qwen2.5:7b-instruct","message":{"role":"assistant","content":"chào."},'
        '"done":false}\n'
        '{"model":"qwen2.5:7b-instruct","message":{"role":"assistant","content":""},'
        '"done":true}\n'
        '{"model":"qwen2.5:7b-instruct","message":{"role":"assistant","content":"ignored"},'
        '"done":false}\n'
    )

    def handler_ok(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is True
        return httpx.Response(200, content=ndjson.encode("utf-8"))

    with OllamaClient(transport=httpx.MockTransport(handler_ok)) as client:
        assert list(client.stream([Message(role="user", content="Chào")])) == ["Xin ", "chào."]

    def handler_err(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"error":"model unloaded"}\n')

    with OllamaClient(transport=httpx.MockTransport(handler_err)) as client:
        with pytest.raises(LLMError):
            list(client.stream([Message(role="user", content="Chào")]))


def test_clients_wrap_transport_errors_and_malformed_json_in_llm_error() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with GeminiClient(api_key="secret", transport=httpx.MockTransport(timeout_handler)) as g_time:
        with pytest.raises(LLMError):
            g_time.generate([Message(role="user", content="Hi")])

    with OllamaClient(transport=httpx.MockTransport(connect_handler)) as o_conn:
        with pytest.raises(LLMError):
            o_conn.generate([Message(role="user", content="Hi")])

    with GeminiClient(
        api_key="secret",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="not-json")),
    ) as g_bad_json:
        with pytest.raises(LLMError):
            g_bad_json.generate([Message(role="user", content="Hi")])

    with GeminiClient(
        api_key="secret",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"candidates": []})),
    ) as g_empty:
        with pytest.raises(LLMError):
            g_empty.generate([Message(role="user", content="Hi")])

    with OllamaClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"error": "model not found"})
        )
    ) as o_err:
        with pytest.raises(LLMError):
            o_err.generate([Message(role="user", content="Hi")])


def test_validation_and_close_guards() -> None:
    with pytest.raises(ValueError):
        Message(role="invalid", content="hi")  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        GeminiClient(api_key="   ")

    with pytest.raises(ValueError):
        GeminiClient(api_key="k", model="  ")

    with pytest.raises(ValueError):
        GeminiClient(api_key="k", base_url="ftp://example.com")

    with pytest.raises(ValueError):
        OllamaClient(base_url="data/index")

    with pytest.raises(ValueError):
        OllamaClient(model=" ")

    g_client = GeminiClient(
        api_key="k",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})),
    )
    with pytest.raises(LLMError):
        g_client.generate([])
    with pytest.raises(LLMError):
        g_client.generate([Message(role="system", content="only system")])
    with pytest.raises(LLMError):
        g_client.generate([Message(role="tool", content="{}", name=None)])
    g_client.close()
    with pytest.raises(RuntimeError):
        g_client.generate([Message(role="user", content="hi")])
    with pytest.raises(RuntimeError):
        list(g_client.stream([Message(role="user", content="hi")]))

    o_client = OllamaClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})),
    )
    with pytest.raises(LLMError):
        o_client.generate([])
    o_client.close()
    with pytest.raises(RuntimeError):
        o_client.generate([Message(role="user", content="hi")])
    with pytest.raises(RuntimeError):
        list(o_client.stream([Message(role="user", content="hi")]))
