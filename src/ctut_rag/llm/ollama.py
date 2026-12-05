import json
import time
from collections.abc import Iterator
from typing import Any

import httpx

from ctut_rag.llm.base import (
    LLMError,
    LLMResponse,
    Message,
    ToolCall,
    ToolSpec,
    build_http_client,
    optional_int,
    sanitize_error_detail,
    validate_http_url,
)


class OllamaClient:
    """Local Ollama REST client targeting the ``/api/chat`` endpoint."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "qwen2.5:7b-instruct",
        *,
        timeout: float = 300.0,
        keep_alive: str | int | None = None,
        options: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        cleaned_model = model.strip()
        if not cleaned_model:
            raise ValueError("model cho OllamaClient không được rỗng.")

        self._base_url = validate_http_url(base_url, name="base_url")
        self._model = cleaned_model
        self._keep_alive = keep_alive
        self._options = dict(options) if options is not None else None
        self._client, self._owns_client = build_http_client(
            timeout=timeout,
            transport=transport,
            client=client,
        )
        self._closed = False

    @property
    def model_id(self) -> str:
        return f"ollama/{self._model}"

    def close(self) -> None:
        """Close the underlying ``httpx.Client`` if owned by this instance."""
        if not self._closed:
            self._closed = True
            if self._owns_client:
                self._client.close()

    def __enter__(self) -> "OllamaClient":
        self._ensure_open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("OllamaClient đã được đóng.")

    def _chat_url(self) -> str:
        return f"{self._base_url}/api/chat"

    def _build_payload(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        if not messages:
            raise LLMError("Danh sách messages không được rỗng.")

        mapped_messages: list[dict[str, Any]] = []
        for msg in messages:
            entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.role == "tool":
                tool_name = msg.name.strip() if isinstance(msg.name, str) else ""
                if not tool_name:
                    raise LLMError("Message với role='tool' cho Ollama bắt buộc phải có name.")
                entry["tool_name"] = tool_name
            if msg.role == "assistant" and msg.tool_calls:
                entry["tool_calls"] = [
                    {"function": {"name": tc.name, "arguments": tc.arguments}}
                    for tc in msg.tool_calls
                ]
            mapped_messages.append(entry)

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": mapped_messages,
            "stream": stream,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": spec.parameters,
                    },
                }
                for spec in tools
            ]
        if self._keep_alive is not None:
            payload["keep_alive"] = self._keep_alive
        if self._options is not None:
            payload["options"] = self._options
        return payload

    @staticmethod
    def _http_error(response: httpx.Response) -> LLMError:
        detail = ""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("error"), str):
            detail = payload["error"]
        if not detail:
            detail = response.text or response.reason_phrase or "HTTP error"
        return LLMError(
            f"Lỗi Ollama HTTP {response.status_code}: {sanitize_error_detail(detail)}",
            status_code=response.status_code,
        )

    @staticmethod
    def _parse_tool_calls(raw_calls: Any) -> list[ToolCall]:
        if raw_calls is None:
            return []
        if not isinstance(raw_calls, list):
            raise LLMError("Trường tool_calls từ Ollama không phải list.")

        parsed: list[ToolCall] = []
        for item in raw_calls:
            if not isinstance(item, dict):
                raise LLMError("Phần tử tool_calls từ Ollama không hợp lệ.")
            fn = item.get("function")
            if not isinstance(fn, dict):
                raise LLMError("tool_call từ Ollama thiếu trường function.")
            name = fn.get("name")
            if not isinstance(name, str) or not name.strip():
                raise LLMError("tool_call từ Ollama thiếu tên hàm hợp lệ.")

            raw_args = fn.get("arguments", {})
            if raw_args is None:
                raw_args = {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError as exc:
                    raise LLMError("arguments dạng chuỗi từ Ollama không phải JSON.") from exc
            if not isinstance(raw_args, dict):
                raise LLMError("arguments của tool_call từ Ollama phải là JSON object.")

            parsed.append(ToolCall(name=name.strip(), arguments=raw_args))
        return parsed

    @classmethod
    def _extract_message(cls, payload: Any) -> tuple[str, list[ToolCall]]:
        if not isinstance(payload, dict):
            raise LLMError("Phản hồi Ollama không phải JSON object hợp lệ.")
        if isinstance(payload.get("error"), str) and payload["error"].strip():
            raise LLMError(f"Lỗi từ Ollama: {sanitize_error_detail(payload['error'])}")

        message = payload.get("message")
        if not isinstance(message, dict):
            raise LLMError("Phản hồi Ollama thiếu trường message.")

        raw_content = message.get("content", "")
        if raw_content is None:
            raw_content = ""
        if not isinstance(raw_content, str):
            raise LLMError("Trường message.content từ Ollama phải là chuỗi.")

        tool_calls = cls._parse_tool_calls(message.get("tool_calls"))
        return raw_content, tool_calls

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        """Send a non-streaming ``/api/chat`` completion request."""
        self._ensure_open()
        payload = self._build_payload(messages, tools, stream=False)
        t0 = time.perf_counter()

        try:
            response = self._client.post(self._chat_url(), json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"Lỗi kết nối tới Ollama: {sanitize_error_detail(str(exc))}") from exc

        if response.is_error:
            raise self._http_error(response)

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError("Phản hồi từ Ollama không phải JSON hợp lệ.") from exc

        text, tool_calls = self._extract_message(data)
        raw_model = data.get("model")
        model_name = (
            raw_model if isinstance(raw_model, str) and raw_model.strip() else self._model
        )
        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            latency_s=time.perf_counter() - t0,
            input_tokens=optional_int(data.get("prompt_eval_count")),
            output_tokens=optional_int(data.get("eval_count")),
            model=model_name,
        )

    def stream(self, messages: list[Message]) -> Iterator[str]:
        """Yield generated text deltas from Ollama's NDJSON ``/api/chat`` stream."""
        # Validate eagerly so callers fail before an HTTP 200 streaming response starts.
        self._ensure_open()
        payload = self._build_payload(messages, tools=None, stream=True)
        return self._iter_stream(payload)

    def _iter_stream(self, payload: dict[str, Any]) -> Iterator[str]:
        saw_done = False
        try:
            with self._client.stream("POST", self._chat_url(), json=payload) as response:
                if response.is_error:
                    response.read()
                    raise self._http_error(response)

                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError as exc:
                        raise LLMError("Dòng NDJSON từ Ollama không phải JSON hợp lệ.") from exc

                    if (
                        isinstance(chunk, dict)
                        and isinstance(chunk.get("error"), str)
                        and chunk["error"].strip()
                    ):
                        raise LLMError(
                            f"Lỗi stream từ Ollama: {sanitize_error_detail(chunk['error'])}"
                        )

                    if not isinstance(chunk, dict):
                        raise LLMError("Phần tử NDJSON từ Ollama không hợp lệ.")

                    message = chunk.get("message")
                    if isinstance(message, dict):
                        text = message.get("content")
                        if text is not None and not isinstance(text, str):
                            raise LLMError(
                                "Trường message.content từ Ollama stream phải là chuỗi."
                            )
                        if isinstance(text, str) and text:
                            yield text
                    elif chunk.get("done") is not True:
                        raise LLMError("Dòng NDJSON từ Ollama thiếu trường message.")

                    if chunk.get("done") is True:
                        saw_done = True
                        return

            if not saw_done:
                raise LLMError("Stream từ Ollama kết thúc trước khi nhận done=true.")
        except httpx.HTTPError as exc:
            raise LLMError(
                f"Lỗi kết nối stream tới Ollama: {sanitize_error_detail(str(exc))}"
            ) from exc
