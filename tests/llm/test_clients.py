import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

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
from ctut_rag.llm.base import build_http_client, sanitize_error_detail, validate_http_url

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
                    "thoughtsTokenCount": 7,
                    "totalTokenCount": 145,
                },
                "modelVersion": "gemini-2.5-flash-001",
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
    assert resp.thinking_tokens == 7
    assert resp.model == "gemini-2.5-flash-001"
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
        parameters=SHARED_TOOL_SCHEMA,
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
                    "parametersJsonSchema": SHARED_TOOL_SCHEMA,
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
        "role": "user",
        "parts": [
            {"functionResponse": {"name": "compute_gpa", "response": {"gpa4": 3.5}}},
            {
                "functionResponse": {
                    "name": "compute_gpa",
                    "response": {"result": "raw text result"},
                }
            },
        ],
    }
    assert len(second_contents) == 3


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
        parameters=SHARED_TOOL_SCHEMA,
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
                "parameters": SHARED_TOOL_SCHEMA,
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
        body = (
            f"internal server failure key={secret_key}"
            if backend == "gemini"
            else "internal server failure"
        )
        return httpx.Response(500, text=body)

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
    assert exc_info.value.__cause__ is None
    if backend == "gemini":
        assert "[REDACTED]" in str(exc_info.value)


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
    assert captured[0].url.path.endswith(
        "/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent"
    )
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

    with GeminiClient(
        api_key="secret",
        sleep_fn=lambda _: None,
        transport=httpx.MockTransport(timeout_handler),
    ) as g_time:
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


def test_gemini_parallel_tool_calls_round_trip_in_one_user_turn() -> None:
    captured_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        if len(captured_bodies) == 1:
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
                                            "args": {"courses": [{"credits": 3, "score10": 9.0}]},
                                        },
                                        "thoughtSignature": "sig-1",
                                    },
                                    {
                                        "functionCall": {
                                            "name": "check_scholarship",
                                            "args": {"gpa4": 3.8, "conduct_score": 90},
                                        }
                                    },
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Đã xử lý xong."}]}}]},
        )

    tools = [
        ToolSpec(name="compute_gpa", description="Tính GPA", parameters=SHARED_TOOL_SCHEMA),
        ToolSpec(
            name="check_scholarship",
            description="Xét học bổng",
            parameters={
                "type": "object",
                "properties": {
                    "gpa4": {"type": "number"},
                    "conduct_score": {"type": "number"},
                },
                "required": ["gpa4", "conduct_score"],
                "additionalProperties": False,
            },
        ),
    ]

    with GeminiClient(
        api_key="secret-key", transport=httpx.MockTransport(handler)
    ) as client:
        first = client.generate([Message(role="user", content="Tính GPA và học bổng")], tools)
        assert [tc.name for tc in first.tool_calls] == ["compute_gpa", "check_scholarship"]
        assert first.tool_calls[0].thought_signature == "sig-1"

        second = client.generate(
            [
                Message(role="user", content="Tính GPA và học bổng"),
                Message(role="assistant", content="", tool_calls=first.tool_calls),
                Message(role="tool", content='{"gpa4": 3.8}', name="compute_gpa"),
                Message(role="tool", content='{"eligible": true}', name="check_scholarship"),
            ],
            tools,
        )

    assert second.text == "Đã xử lý xong."
    contents = captured_bodies[1]["contents"]
    assert len(contents) == 3
    assert contents[1]["role"] == "model"
    assert len(contents[1]["parts"]) == 2
    assert contents[2]["role"] == "user"
    assert [part["functionResponse"]["name"] for part in contents[2]["parts"]] == [
        "compute_gpa",
        "check_scholarship",
    ]
    declarations = captured_bodies[1]["tools"][0]["functionDeclarations"]
    assert all("parametersJsonSchema" in decl for decl in declarations)
    assert all("parameters" not in decl for decl in declarations)


def test_gemini_retry_after_accepts_http_date_and_caps_excessive_delay() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler_date(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            past = format_datetime(
                datetime.now(UTC) - timedelta(seconds=5), usegmt=True
            )
            return httpx.Response(503, headers={"Retry-After": past}, text="busy")
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]},
        )

    with GeminiClient(
        api_key="secret-key",
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler_date),
    ) as client:
        resp = client.generate([Message(role="user", content="Hi")])

    assert resp.text == "OK"
    assert attempts == 2
    assert sleeps == [0.0]

    cap_attempts = 0
    cap_sleeps: list[float] = []

    def handler_cap(request: httpx.Request) -> httpx.Response:
        nonlocal cap_attempts
        cap_attempts += 1
        return httpx.Response(429, headers={"Retry-After": "3600"}, text="quota")

    with GeminiClient(
        api_key="secret-key",
        max_retry_delay_s=10.0,
        sleep_fn=cap_sleeps.append,
        transport=httpx.MockTransport(handler_cap),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            client.generate([Message(role="user", content="Hi")])

    assert exc_info.value.status_code == 429
    assert cap_attempts == 1
    assert cap_sleeps == []


def test_gemini_stream_retries_503_and_raises_after_exhaustion() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler_ok(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, headers={"Retry-After": "0.5"}, text="busy")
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
    assert attempts == 2
    assert sleeps == [0.5]

    exhausted = 0

    def handler_exhausted(request: httpx.Request) -> httpx.Response:
        nonlocal exhausted
        exhausted += 1
        return httpx.Response(503, text="still busy")

    with GeminiClient(
        api_key="secret-key",
        sleep_fn=lambda _: None,
        transport=httpx.MockTransport(handler_exhausted),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Hi")]))
    assert exc_info.value.status_code == 503
    assert exhausted == 3


def test_gemini_safety_blocks_and_blocking_finish_reasons_raise() -> None:
    blocked = GeminiClient(
        api_key="secret-key",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, json={"promptFeedback": {"blockReason": "SAFETY"}}
            )
        ),
    )
    with blocked:
        with pytest.raises(LLMError, match="SAFETY"):
            blocked.generate([Message(role="user", content="Hi")])

    blocked_sse = b'data: {"promptFeedback":{"blockReason":"SAFETY"}}\n\n'
    with GeminiClient(
        api_key="secret-key",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=blocked_sse)
        ),
    ) as blocked_stream:
        with pytest.raises(LLMError, match="SAFETY"):
            list(blocked_stream.stream([Message(role="user", content="Hi")]))

    finished = GeminiClient(
        api_key="secret-key",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, json={"candidates": [{"finishReason": "PROHIBITED_CONTENT"}]}
            )
        ),
    )
    with finished:
        with pytest.raises(LLMError, match="PROHIBITED_CONTENT"):
            finished.generate([Message(role="user", content="Hi")])

    sse = b'data: {"candidates":[{"finishReason":"SAFETY"}]}\n\n'
    with GeminiClient(
        api_key="secret-key",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=sse)),
    ) as streamed:
        with pytest.raises(LLMError, match="SAFETY"):
            list(streamed.stream([Message(role="user", content="Hi")]))

    with GeminiClient(
        api_key="secret-key",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "một phần"}]},
                            "finishReason": "MAX_TOKENS",
                        }
                    ]
                },
            )
        ),
    ) as truncated:
        assert (
            truncated.generate([Message(role="user", content="Hi")]).text == "một phần"
        )


def test_gemini_redacts_api_key_in_transport_and_sse_errors() -> None:
    secret = "AIza-SUPER-SECRET-KEY"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"connection failed for key={secret}", request=request)

    with GeminiClient(
        api_key=secret,
        sleep_fn=lambda _: None,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            client.generate([Message(role="user", content="Hi")])

    assert secret not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    sse = f'data: {{"error":{{"message":"invalid key {secret}"}}}}\n\n'.encode()
    with GeminiClient(
        api_key=secret,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=sse)),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Hi")]))

    assert secret not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)


def test_clients_stream_validate_eagerly() -> None:
    g_client = GeminiClient(
        api_key="secret-key",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})),
    )
    with pytest.raises(LLMError):
        g_client.stream([])
    g_client.close()
    with pytest.raises(RuntimeError):
        g_client.stream([Message(role="user", content="hi")])

    o_client = OllamaClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})),
    )
    with pytest.raises(LLMError):
        o_client.stream([])
    o_client.close()
    with pytest.raises(RuntimeError):
        o_client.stream([Message(role="user", content="hi")])


def test_ollama_null_arguments_options_and_tool_name_handling() -> None:
    captured_bodies: list[dict] = []
    call_num = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_num
        call_num += 1
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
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
                                    "name": " compute_gpa ",
                                    "arguments": None,
                                }
                            }
                        ],
                    },
                    "done": True,
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:7b-instruct",
                "message": {"role": "assistant", "content": "Đã xong."},
                "done": True,
            },
        )

    tool = ToolSpec(name="compute_gpa", description="Tính GPA", parameters=SHARED_TOOL_SCHEMA)
    with OllamaClient(
        keep_alive="30m",
        options={"num_ctx": 4096, "num_predict": 64},
        transport=httpx.MockTransport(handler),
    ) as client:
        first = client.generate([Message(role="user", content="Tính GPA")], [tool])
        assert first.tool_calls == [ToolCall(name="compute_gpa", arguments={})]

        second = client.generate(
            [
                Message(role="user", content="Tính GPA"),
                Message(role="assistant", content="", tool_calls=first.tool_calls),
                Message(role="tool", content="{}", name="  compute_gpa  "),
            ],
            [tool],
        )
        assert second.text == "Đã xong."

        with pytest.raises(LLMError):
            client.generate([Message(role="tool", content="{}", name="   ")])

    assert captured_bodies[0]["keep_alive"] == "30m"
    assert captured_bodies[0]["options"] == {"num_ctx": 4096, "num_predict": 64}
    assert captured_bodies[1]["messages"][2]["tool_name"] == "compute_gpa"


def test_ollama_stream_errors_and_incomplete_streams() -> None:
    with OllamaClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(500, text="boom"))
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            list(client.stream([Message(role="user", content="Hi")]))
    assert exc_info.value.status_code == 500

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with OllamaClient(transport=httpx.MockTransport(timeout_handler)) as client:
        with pytest.raises(LLMError):
            list(client.stream([Message(role="user", content="Hi")]))

    with OllamaClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=b"{not-json}\n")
        )
    ) as client:
        with pytest.raises(LLMError, match="NDJSON"):
            list(client.stream([Message(role="user", content="Hi")]))

    incomplete = b'{"message":{"content":"hi"},"done":false}\n'
    with OllamaClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=incomplete))
    ) as client:
        with pytest.raises(LLMError, match="done=true"):
            list(client.stream([Message(role="user", content="Hi")]))

    non_string = b'{"message":{"content":123},"done":false}\n'
    with OllamaClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=non_string))
    ) as client:
        with pytest.raises(LLMError, match="chuỗi"):
            list(client.stream([Message(role="user", content="Hi")]))


def test_close_does_not_close_caller_owned_http_client() -> None:
    shared = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={}))
    )
    gemini = GeminiClient(api_key="secret-key", client=shared)
    gemini.close()
    assert shared.is_closed is False

    ollama = OllamaClient(client=shared)
    ollama.close()
    assert shared.is_closed is False
    shared.close()


def test_numeric_guards_reject_nan_and_infinity() -> None:
    with pytest.raises(ValueError):
        GeminiClient(api_key="k", timeout=float("nan"))
    with pytest.raises(ValueError):
        GeminiClient(api_key="k", backoff_base_s=float("nan"))
    with pytest.raises(ValueError):
        GeminiClient(api_key="k", backoff_base_s=float("inf"))
    with pytest.raises(ValueError):
        GeminiClient(api_key="k", max_retry_delay_s=float("nan"))
    with pytest.raises(ValueError):
        OllamaClient(timeout=float("inf"))


def test_gemini_payload_without_tools_flattens_historical_tool_turns() -> None:
    captured_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": "Kết luận cuối cùng."}]},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    with GeminiClient(api_key="test-key", transport=httpx.MockTransport(handler)) as client:
        resp = client.generate(
            [
                Message(role="user", content="Tính GPA"),
                Message(
                    role="assistant",
                    content="",
                    tool_calls=[
                        ToolCall(
                            name="compute_gpa",
                            arguments={"courses": [{"name": "A", "credits": 3, "score10": 9.0}]},
                            thought_signature="sig-1",
                        )
                    ],
                ),
                Message(role="tool", content='{"gpa4": 3.8}', name="compute_gpa"),
            ],
            tools=None,
        )

    assert resp.text == "Kết luận cuối cùng."
    body = captured_bodies[0]
    assert "tools" not in body
    # No orphaned functionCall or functionResponse parts when tools is omitted
    for turn in body["contents"]:
        assert turn["role"] in ("user", "model")
        for part in turn["parts"]:
            assert "functionCall" not in part
            assert "functionResponse" not in part
            assert isinstance(part.get("text"), str)
    joined_text = " ".join(p["text"] for t in body["contents"] for p in t["parts"])
    assert "3.8" in joined_text


class _FailingByteStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes], error: Exception | None = None) -> None:
        self._chunks = chunks
        self._error = error

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks
        if self._error is not None:
            raise self._error


def test_gemini_generate_retries_transient_transport_errors_and_succeeds() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler_recover(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadError("[WinError 10054] connection reset", request=request)
        if attempts == 2:
            raise httpx.RemoteProtocolError("peer closed", request=request)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"role": "model", "parts": [{"text": "OK"}]}}]},
        )

    with GeminiClient(
        api_key="secret-key",
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler_recover),
    ) as client:
        resp = client.generate([Message(role="user", content="Xin chào")])

    assert resp.text == "OK"
    assert attempts == 3
    assert sleeps == [1.0, 2.0]

    secret = "AIza-RETRY-SECRET"
    exhaust_attempts = 0
    exhaust_sleeps: list[float] = []

    def handler_exhaust(request: httpx.Request) -> httpx.Response:
        nonlocal exhaust_attempts
        exhaust_attempts += 1
        raise httpx.ReadError(f"[WinError 10054] failed key={secret}", request=request)

    with GeminiClient(
        api_key=secret,
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=exhaust_sleeps.append,
        transport=httpx.MockTransport(handler_exhaust),
    ) as client:
        with pytest.raises(LLMError) as exc_info:
            client.generate([Message(role="user", content="Xin chào")])

    assert exhaust_attempts == 3
    assert exhaust_sleeps == [1.0, 2.0]
    assert exc_info.value.status_code is None
    assert secret not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    non_retry_attempts = 0
    non_retry_sleeps: list[float] = []

    def handler_local_err(request: httpx.Request) -> httpx.Response:
        nonlocal non_retry_attempts
        non_retry_attempts += 1
        raise httpx.LocalProtocolError("bad header", request=request)

    with GeminiClient(
        api_key=secret,
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=non_retry_sleeps.append,
        transport=httpx.MockTransport(handler_local_err),
    ) as client:
        with pytest.raises(LLMError):
            client.generate([Message(role="user", content="Xin chào")])

    assert non_retry_attempts == 1
    assert non_retry_sleeps == []

    # TimeoutException retries with exponential backoff clamped by max_retry_delay_s
    cap_attempts = 0
    cap_sleeps: list[float] = []

    def handler_timeout_clamp(request: httpx.Request) -> httpx.Response:
        nonlocal cap_attempts
        cap_attempts += 1
        if cap_attempts < 3:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"role": "model", "parts": [{"text": "OK"}]}}]},
        )

    with GeminiClient(
        api_key=secret,
        max_retries=2,
        backoff_base_s=5.0,
        max_retry_delay_s=6.0,
        sleep_fn=cap_sleeps.append,
        transport=httpx.MockTransport(handler_timeout_clamp),
    ) as client:
        resp_timeout = client.generate([Message(role="user", content="Xin chào")])

    assert resp_timeout.text == "OK"
    assert cap_attempts == 3
    assert cap_sleeps == [5.0, 6.0]


def test_gemini_stream_retries_pretoken_transport_error_but_not_midstream() -> None:
    # Case 1: Error after thought-only frame but before any visible token -> safe to retry
    attempts = 0
    sleeps: list[float] = []
    thought_frame = (
        b'data: {"candidates":[{"content":{"parts":[{"text":"suy nghi","thought":true}]}}]}\n\n'
    )
    ok_frame = b'data: {"candidates":[{"content":{"parts":[{"text":"Xin ch\xc3\xa0o"}]}}]}\n\n'

    def handler_pretoken(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                200,
                stream=_FailingByteStream(
                    [thought_frame],
                    error=httpx.RemoteProtocolError("reset", request=request),
                ),
            )
        return httpx.Response(200, content=ok_frame)

    with GeminiClient(
        api_key="secret-key",
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(handler_pretoken),
    ) as client:
        assert list(client.stream([Message(role="user", content="Chào")])) == ["Xin chào"]

    assert attempts == 2
    assert sleeps == [1.0]

    # Case 2: Mid-stream error AFTER yielding visible token -> do NOT retry/duplicate
    secret = "AIza-MIDSTREAM-SECRET"
    mid_attempts = 0
    mid_sleeps: list[float] = []
    part1_frame = b'data: {"candidates":[{"content":{"parts":[{"text":"Ph\xe1\xba\xa7n 1"}]}}]}\n\n'

    def handler_midstream(request: httpx.Request) -> httpx.Response:
        nonlocal mid_attempts
        mid_attempts += 1
        return httpx.Response(
            200,
            stream=_FailingByteStream(
                [part1_frame],
                error=httpx.ReadError(f"WinError 10054 key={secret}", request=request),
            ),
        )

    received: list[str] = []
    with GeminiClient(
        api_key=secret,
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=mid_sleeps.append,
        transport=httpx.MockTransport(handler_midstream),
    ) as client:
        gen = client.stream([Message(role="user", content="Chào")])
        with pytest.raises(LLMError) as exc_info:
            for chunk in gen:
                received.append(chunk)

    assert received == ["Phần 1"]
    assert mid_attempts == 1
    assert mid_sleeps == []
    assert secret not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    # Case 3: Exhausted retries before any visible token -> raises LLMError after all retries
    exhaust_attempts = 0
    exhaust_sleeps: list[float] = []

    def handler_connect_exhaust(request: httpx.Request) -> httpx.Response:
        nonlocal exhaust_attempts
        exhaust_attempts += 1
        raise httpx.ConnectError("connection reset", request=request)

    with GeminiClient(
        api_key=secret,
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=exhaust_sleeps.append,
        transport=httpx.MockTransport(handler_connect_exhaust),
    ) as client:
        with pytest.raises(LLMError):
            list(client.stream([Message(role="user", content="Chào")]))

    assert exhaust_attempts == 3
    assert exhaust_sleeps == [1.0, 2.0]

    # Case 4: Non-retryable LocalProtocolError on stream() raises immediately without retry
    stream_local_attempts = 0
    stream_local_sleeps: list[float] = []

    def handler_stream_local(request: httpx.Request) -> httpx.Response:
        nonlocal stream_local_attempts
        stream_local_attempts += 1
        raise httpx.LocalProtocolError("bad header", request=request)

    with GeminiClient(
        api_key=secret,
        max_retries=2,
        backoff_base_s=1.0,
        sleep_fn=stream_local_sleeps.append,
        transport=httpx.MockTransport(handler_stream_local),
    ) as client:
        with pytest.raises(LLMError):
            list(client.stream([Message(role="user", content="Chào")]))

    assert stream_local_attempts == 1
    assert stream_local_sleeps == []


def test_sanitize_error_detail_redacts_bearer_and_multiple_secrets_longest_first() -> None:
    raw = "err Authorization: Bearer " + ("x" * 20) + " key=sk-short-plus-long key=sk-short"
    out = sanitize_error_detail(
        raw,
        secret="sk-short",
        secrets=["sk-short-plus-long", None, ""],
        max_len=45,
    )
    assert "x" * 10 not in out
    assert "Bearer [REDACTED]" in out
    assert "sk-short-plus-long" not in out
    assert "sk-short" not in out
    assert "-plus-long" not in out

    # Case without `secret` (e.g. pipeline.py:365) and lowercase bearer before max_len truncation
    out_no_secret = sanitize_error_detail("header: bearer " + ("y" * 50) + " tail", max_len=35)
    assert "Bearer [REDACTED]" in out_no_secret
    assert "y" * 10 not in out_no_secret

    # Longest-first replacement even when full output fits within max_len
    out_full = sanitize_error_detail(
        "a=sk-short-plus-long b=sk-short bearer tok-123",
        secret="sk-short",
        secrets=["sk-short-plus-long"],
        max_len=200,
    )
    assert out_full == "a=[REDACTED] b=[REDACTED] Bearer [REDACTED]"


def test_validate_http_url_forbids_credentials_and_query() -> None:
    cleaned = validate_http_url(
        "https://demo.trycloudflare.com/v1/",
        forbid_credentials_or_query=True,
    )
    assert cleaned == "https://demo.trycloudflare.com/v1"
    for bad_url in [
        "https://u:p@host.example/v1",
        "https://host.example/v1?api_key=abc",
        "https://host.example/v1#frag",
        "https://@host.example/v1",
        "https://host.example/v1?",
    ]:
        with pytest.raises(ValueError):
            validate_http_url(bad_url, forbid_credentials_or_query=True)

    # Default forbid_credentials_or_query=False preserves legacy behavior
    assert validate_http_url("https://u:p@host.example/v1?api_key=abc/") == (
        "https://u:p@host.example/v1?api_key=abc"
    )


def test_build_http_client_follow_redirects_default_false_and_override() -> None:
    default_client, owns = build_http_client(timeout=5.0, transport=None, client=None)
    try:
        assert owns is True
        assert default_client.follow_redirects is False
    finally:
        default_client.close()

    redirect_client, owns_redirect = build_http_client(
        timeout=5.0,
        transport=None,
        client=None,
        follow_redirects=True,
    )
    try:
        assert owns_redirect is True
        assert redirect_client.follow_redirects is True
    finally:
        redirect_client.close()


def test_gemini_temperature_payload_stream_validation_and_cache_params(tmp_path) -> None:
    from eval.cache import CachingLLM

    captured_generate: list[dict] = []
    captured_stream: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if ":streamGenerateContent" in request.url.path:
            captured_stream.append(body)
            sse = (
                'data: {"candidates":[{"content":{"parts":[{"text":"Xin chào"}]}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=sse,
            )
        captured_generate.append(body)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": "OK"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 1},
            },
        )

    transport = httpx.MockTransport(handler)
    with GeminiClient(api_key="k-temp", model="gemini-3.5-flash-lite", transport=transport) as cli:
        assert cli.cache_params == {"temperature": 0.0}
        cli.generate([Message(role="user", content="Hi")])
        assert list(cli.stream([Message(role="user", content="Hi")])) == ["Xin chào"]
    assert captured_generate[0]["generationConfig"] == {"temperature": 0.0}
    assert captured_stream[0]["generationConfig"] == {"temperature": 0.0}

    # Integer 0 coerces to float 0.0 for deterministic cache keys.
    with GeminiClient(
        api_key="k-temp", model="gemini-3.5-flash-lite", temperature=0, transport=transport
    ) as cli_int:
        assert cli_int.cache_params == {"temperature": 0.0}
        assert isinstance(cli_int.cache_params["temperature"], float)

    # temperature=None omits generationConfig and yields empty cache_params.
    with GeminiClient(
        api_key="k-temp", model="gemini-3.5-flash-lite", temperature=None, transport=transport
    ) as cli_none:
        assert cli_none.cache_params == {}
        cli_none.generate([Message(role="user", content="No temp")])
    assert "generationConfig" not in captured_generate[-1]

    for bad_temp in (True, False, -0.1, 2.1, float("nan"), float("inf"), "0.5"):
        with pytest.raises(ValueError, match="temperature"):
            GeminiClient(
                api_key="k-temp",
                model="gemini-3.5-flash-lite",
                temperature=bad_temp,  # type: ignore[arg-type]
                transport=transport,
            )

    cfg = Settings(_env_file=None, llm_backend="gemini", gemini_api_key="k-temp")
    cfg_custom = Settings(
        _env_file=None, llm_backend="gemini", gemini_api_key="k-temp", gemini_temperature=0.4
    )
    made_default = make_client(cfg)
    made_custom = make_client(cfg_custom)
    try:
        assert made_default.cache_params == {"temperature": 0.0}  # type: ignore[attr-defined]
        assert made_custom.cache_params == {"temperature": 0.4}  # type: ignore[attr-defined]
    finally:
        made_default.close()  # type: ignore[attr-defined]
        made_custom.close()  # type: ignore[attr-defined]

    # CachingLLM must distinguish cache keys across Gemini temperatures.
    cache_file = tmp_path / "gem_temp_cache.jsonl"
    msgs = [Message(role="user", content="So sánh nhiệt độ")]
    with GeminiClient(
        api_key="k-temp", model="gemini-3.5-flash-lite", temperature=0.0, transport=transport
    ) as g0:
        with CachingLLM(g0, cache_file, owns_inner=False) as c0:
            c0.generate(msgs)
            assert len(captured_generate) == 3
            c0.generate(msgs)
            assert len(captured_generate) == 3  # cache hit
    with GeminiClient(
        api_key="k-temp", model="gemini-3.5-flash-lite", temperature=0.4, transport=transport
    ) as g4:
        with CachingLLM(g4, cache_file, owns_inner=False) as c4:
            c4.generate(msgs)
            assert len(captured_generate) == 4  # cache miss due to temperature change
