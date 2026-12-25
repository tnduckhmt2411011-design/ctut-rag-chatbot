import json
import math
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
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

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_RETRYABLE_STATUS_CODES = frozenset({429, 503})
_RETRYABLE_TRANSPORT_ERRORS: tuple[type[httpx.HTTPError], ...] = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)
_BLOCKING_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "PROHIBITED_CONTENT",
        "MALFORMED_FUNCTION_CALL",
        "BLOCKLIST",
        "SPII",
        "IMAGE_SAFETY",
    }
)


class GeminiClient:
    """Google Gemini REST client using the ``v1beta`` generateContent endpoints."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        temperature: float | None = 0.0,
        max_retries: int = 2,
        backoff_base_s: float = 1.0,
        max_retry_delay_s: float = 30.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ValueError("api_key cho GeminiClient không được rỗng.")
        cleaned_model = model.strip().removeprefix("models/")
        if not cleaned_model:
            raise ValueError("model cho GeminiClient không được rỗng.")
        if max_retries < 0:
            raise ValueError("max_retries phải >= 0.")
        if not math.isfinite(backoff_base_s) or backoff_base_s < 0:
            raise ValueError("backoff_base_s phải là số hữu hạn >= 0.")
        if not math.isfinite(max_retry_delay_s) or max_retry_delay_s <= 0:
            raise ValueError("max_retry_delay_s phải là số hữu hạn lớn hơn 0.")
        if temperature is not None and (
            isinstance(temperature, bool)
            or not isinstance(temperature, (int, float))
            or not math.isfinite(temperature)
            or not (0.0 <= float(temperature) <= 2.0)
        ):
            raise ValueError("temperature phải là số hữu hạn trong khoảng [0, 2].")

        self._api_key = cleaned_key
        self._model = cleaned_model
        self._base_url = validate_http_url(base_url, name="base_url")
        self._temperature: float | None = (
            float(temperature) if temperature is not None else None
        )
        self._max_retries = max_retries
        self._backoff_base_s = backoff_base_s
        self._max_retry_delay_s = max_retry_delay_s
        self._sleep_fn = sleep_fn
        self._client, self._owns_client = build_http_client(
            timeout=timeout,
            transport=transport,
            client=client,
        )
        self._closed = False

    @property
    def model_id(self) -> str:
        return f"gemini/{self._model}"

    @property
    def cache_params(self) -> dict[str, int | float]:
        if self._temperature is not None:
            return {"temperature": self._temperature}
        return {}

    def close(self) -> None:
        """Close the underlying ``httpx.Client`` if owned by this instance."""
        if not self._closed:
            self._closed = True
            if self._owns_client:
                self._client.close()

    def __enter__(self) -> "GeminiClient":
        self._ensure_open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("GeminiClient đã được đóng.")

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }

    def _endpoint(self, action: str) -> str:
        return f"{self._base_url}/models/{self._model}:{action}"

    def _retry_delay(self, response: httpx.Response, attempt: int) -> float | None:
        """Return the retry delay, or ``None`` when the server asks for too long a wait."""
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            raw = retry_after.strip()
            seconds: float | None = None
            try:
                seconds = float(raw)
            except ValueError:
                try:
                    when = parsedate_to_datetime(raw)
                except (TypeError, ValueError):
                    when = None
                if when is not None:
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=UTC)
                    seconds = (when - datetime.now(UTC)).total_seconds()
            if seconds is not None and math.isfinite(seconds):
                if seconds < 0:
                    seconds = 0.0
                if seconds > self._max_retry_delay_s:
                    return None
                return seconds
        return self._backoff_base_s * (2**attempt)

    def _transport_retry_delay(self, attempt: int) -> float:
        """Return bounded exponential backoff delay for transient transport failures."""
        return min(self._backoff_base_s * (2**attempt), self._max_retry_delay_s)

    def _http_error(self, response: httpx.Response) -> LLMError:
        detail = ""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            msg = payload["error"].get("message")
            if isinstance(msg, str):
                detail = msg
        if not detail:
            detail = response.text or response.reason_phrase or "HTTP error"
        safe_detail = sanitize_error_detail(detail, secret=self._api_key)
        return LLMError(
            f"Lỗi Gemini HTTP {response.status_code}: {safe_detail}",
            status_code=response.status_code,
        )

    @staticmethod
    def _tool_response_dict(content: str) -> dict[str, Any]:
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return {"result": content}
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}

    def _build_payload(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> dict[str, Any]:
        if not messages:
            raise LLMError("Danh sách messages không được rỗng.")

        system_texts: list[str] = []
        contents: list[dict[str, Any]] = []
        tool_parts: list[dict[str, Any]] = []
        allow_function_parts = bool(tools)

        def flush_tool_parts() -> None:
            # Gemini requires all functionResponse parts for one model turn to share
            # a single "user" content entry, matching the functionCall parts 1:1.
            if tool_parts:
                contents.append({"role": "user", "parts": list(tool_parts)})
                tool_parts.clear()

        for msg in messages:
            if msg.role == "tool":
                tool_name = msg.name.strip() if isinstance(msg.name, str) else ""
                if not tool_name:
                    raise LLMError("Message với role='tool' cho Gemini bắt buộc phải có name.")
                if allow_function_parts:
                    tool_parts.append(
                        {
                            "functionResponse": {
                                "name": tool_name,
                                "response": self._tool_response_dict(msg.content),
                            }
                        }
                    )
                else:
                    tool_parts.append({"text": f"[Kết quả công cụ {tool_name}]: {msg.content}"})
                continue

            flush_tool_parts()

            if msg.role == "system":
                if msg.content:
                    system_texts.append(msg.content)
                continue
            if msg.role == "user":
                contents.append({"role": "user", "parts": [{"text": msg.content}]})
                continue
            if msg.role == "assistant":
                parts: list[dict[str, Any]] = []
                if msg.content:
                    parts.append({"text": msg.content})
                for tc in msg.tool_calls:
                    if allow_function_parts:
                        fc_part: dict[str, Any] = {
                            "functionCall": {"name": tc.name, "args": tc.arguments}
                        }
                        if tc.thought_signature:
                            fc_part["thoughtSignature"] = tc.thought_signature
                        parts.append(fc_part)
                    else:
                        args_json = json.dumps(tc.arguments, ensure_ascii=False)
                        parts.append({"text": f"[Đã gọi công cụ {tc.name}({args_json})]"})
                if not parts:
                    parts.append({"text": ""})
                contents.append({"role": "model", "parts": parts})

        flush_tool_parts()

        if not contents:
            raise LLMError("Yêu cầu Gemini phải có ít nhất một lượt ngoài system.")

        payload: dict[str, Any] = {"contents": contents}
        if self._temperature is not None:
            payload["generationConfig"] = {"temperature": self._temperature}
        joined_system = "\n\n".join(system_texts)
        if joined_system:
            payload["systemInstruction"] = {"parts": [{"text": joined_system}]}

        if tools:
            declarations: list[dict[str, Any]] = []
            for spec in tools:
                decl: dict[str, Any] = {
                    "name": spec.name,
                    "description": spec.description,
                }
                if spec.parameters:
                    # Standard JSON Schema (lowercase types, additionalProperties, $defs)
                    # is portable to Ollama's OpenAI-compatible tool format.
                    decl["parametersJsonSchema"] = spec.parameters
                declarations.append(decl)
            payload["tools"] = [{"functionDeclarations": declarations}]

        return payload

    def _extract_parts(
        self,
        payload: Any,
        *,
        require_candidate: bool,
    ) -> tuple[list[str], list[ToolCall]]:
        if not isinstance(payload, dict):
            raise LLMError("Phản hồi Gemini không phải JSON object hợp lệ.")
        if isinstance(payload.get("error"), dict):
            msg = payload["error"].get("message") or "Gemini API error"
            detail = sanitize_error_detail(str(msg), secret=self._api_key)
            raise LLMError(f"Lỗi từ Gemini API: {detail}")

        feedback = payload.get("promptFeedback")
        if isinstance(feedback, dict):
            block_reason = feedback.get("blockReason")
            if (
                isinstance(block_reason, str)
                and block_reason.strip()
                and block_reason != "BLOCK_REASON_UNSPECIFIED"
            ):
                raise LLMError(f"Gemini đã chặn yêu cầu (blockReason={block_reason.strip()}).")

        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            if require_candidate:
                raise LLMError("Gemini không trả về candidate nào.")
            return [], []

        first = candidates[0]
        if not isinstance(first, dict):
            raise LLMError("Định dạng candidate từ Gemini không hợp lệ.")
        raw_finish = first.get("finishReason")
        finish_reason = raw_finish.strip().upper() if isinstance(raw_finish, str) else ""
        if finish_reason in _BLOCKING_FINISH_REASONS:
            raise LLMError(
                "Gemini đã dừng phản hồi vì lý do an toàn "
                f"(finishReason={finish_reason})."
            )
        finish_suffix = f" (finishReason={finish_reason})" if finish_reason else ""

        content = first.get("content")
        if content is None:
            if not require_candidate:
                return [], []
            raise LLMError(f"Candidate từ Gemini thiếu trường content{finish_suffix}.")
        if not isinstance(content, dict):
            raise LLMError("Trường content từ Gemini không hợp lệ.")

        parts = content.get("parts")
        if parts is None:
            if not require_candidate:
                return [], []
            raise LLMError(f"Content từ Gemini thiếu danh sách parts{finish_suffix}.")
        if not isinstance(parts, list):
            raise LLMError("Trường parts từ Gemini không phải list.")

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        for part in parts:
            if not isinstance(part, dict) or part.get("thought") is True:
                continue
            text = part.get("text")
            if isinstance(text, str):
                text_chunks.append(text)
            fc = part.get("functionCall")
            if isinstance(fc, dict):
                name = fc.get("name")
                args = fc.get("args", {})
                if not isinstance(name, str) or not name.strip():
                    raise LLMError("functionCall từ Gemini thiếu tên hàm hợp lệ.")
                if args is None:
                    args = {}
                if not isinstance(args, dict):
                    raise LLMError("functionCall.args từ Gemini phải là JSON object.")
                sig = part.get("thoughtSignature")
                tool_calls.append(
                    ToolCall(
                        name=name.strip(),
                        arguments=args,
                        thought_signature=sig if isinstance(sig, str) else None,
                    )
                )

        return text_chunks, tool_calls

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        """Send a synchronous completion request with 429/503 and transport retry/backoff."""
        self._ensure_open()
        payload = self._build_payload(messages, tools)
        url = self._endpoint("generateContent")
        t0 = time.perf_counter()

        response: httpx.Response | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(url, headers=self._headers(), json=payload)
            except _RETRYABLE_TRANSPORT_ERRORS as exc:
                if attempt < self._max_retries:
                    self._sleep_fn(self._transport_retry_delay(attempt))
                    continue
                safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                # Do not chain the raw httpx error: its request headers contain the API key.
                raise LLMError(f"Lỗi kết nối tới Gemini API: {safe_msg}") from None
            except httpx.HTTPError as exc:
                safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                # Do not chain the raw httpx error: its request headers contain the API key.
                raise LLMError(f"Lỗi kết nối tới Gemini API: {safe_msg}") from None

            if (
                response.status_code in _RETRYABLE_STATUS_CODES
                and attempt < self._max_retries
            ):
                delay = self._retry_delay(response, attempt)
                if delay is None:
                    raise self._http_error(response)
                self._sleep_fn(delay)
                continue
            if response.is_error:
                raise self._http_error(response)
            break

        assert response is not None
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError("Phản hồi từ Gemini không phải JSON hợp lệ.") from exc

        text_chunks, tool_calls = self._extract_parts(data, require_candidate=True)
        usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
        raw_model = data.get("modelVersion")
        model_name = (
            raw_model if isinstance(raw_model, str) and raw_model.strip() else self._model
        )
        return LLMResponse(
            text="".join(text_chunks),
            tool_calls=tool_calls,
            latency_s=time.perf_counter() - t0,
            input_tokens=optional_int(usage.get("promptTokenCount")),
            output_tokens=optional_int(usage.get("candidatesTokenCount")),
            model=model_name,
            thinking_tokens=optional_int(usage.get("thoughtsTokenCount")),
        )

    def _flush_sse_event(self, data_lines: list[str]) -> tuple[bool, list[str]]:
        if not data_lines:
            return False, []
        raw_data = "\n".join(data_lines).strip()
        data_lines.clear()
        if not raw_data:
            return False, []
        if raw_data == "[DONE]":
            return True, []
        try:
            payload = json.loads(raw_data)
        except ValueError as exc:
            raise LLMError("Dữ liệu SSE từ Gemini không phải JSON hợp lệ.") from exc
        text_chunks, _ = self._extract_parts(payload, require_candidate=False)
        return False, [chunk for chunk in text_chunks if chunk]

    def stream(self, messages: list[Message]) -> Iterator[str]:
        """Yield generated text deltas over Gemini ``streamGenerateContent?alt=sse``."""
        # Validate eagerly so HTTP 200 is not sent before obvious caller errors surface.
        self._ensure_open()
        payload = self._build_payload(messages, tools=None)
        return self._iter_stream(payload)

    def _iter_stream(self, payload: dict[str, Any]) -> Iterator[str]:
        url = self._endpoint("streamGenerateContent")

        for attempt in range(self._max_retries + 1):
            delay: float | None = None
            yielded_any = False
            try:
                with self._client.stream(
                    "POST",
                    url,
                    params={"alt": "sse"},
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if (
                        response.status_code in _RETRYABLE_STATUS_CODES
                        and attempt < self._max_retries
                    ):
                        response.read()
                        delay = self._retry_delay(response, attempt)
                        if delay is None:
                            raise self._http_error(response)
                    elif response.is_error:
                        response.read()
                        raise self._http_error(response)
                    else:
                        data_lines: list[str] = []
                        for line in response.iter_lines():
                            if not line.strip():
                                done, chunks = self._flush_sse_event(data_lines)
                                for chunk in chunks:
                                    yielded_any = True
                                    yield chunk
                                if done:
                                    return
                                continue
                            if line.startswith("data: "):
                                data_lines.append(line[6:])
                            elif line.startswith("data:"):
                                data_lines.append(line[5:])

                        done, chunks = self._flush_sse_event(data_lines)
                        if not done:
                            for chunk in chunks:
                                yielded_any = True
                                yield chunk
                        return
            except _RETRYABLE_TRANSPORT_ERRORS as exc:
                if not yielded_any and attempt < self._max_retries:
                    delay = self._transport_retry_delay(attempt)
                else:
                    safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                    # Do not chain the raw httpx error: its request headers contain the API key.
                    raise LLMError(f"Lỗi stream từ Gemini API: {safe_msg}") from None
            except httpx.HTTPError as exc:
                safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                # Do not chain the raw httpx error: its request headers contain the API key.
                raise LLMError(f"Lỗi stream từ Gemini API: {safe_msg}") from None

            if delay is None:
                raise LLMError("Không thể xác định thời gian chờ retry cho Gemini.")
            # Sleep only after the streaming response context has been released.
            self._sleep_fn(delay)
