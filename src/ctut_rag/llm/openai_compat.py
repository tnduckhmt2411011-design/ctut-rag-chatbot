import json
import logging
import math
import time
from collections import deque
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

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

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
_RETRYABLE_TRANSPORT_ERRORS: tuple[type[httpx.HTTPError], ...] = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)
_BLOCKING_FINISH_REASONS = frozenset({"content_filter", "error"})
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_OPEN_THINK_TAG = "<think>"
_CLOSE_THINK_TAG = "</think>"


class _ThinkTagStreamFilter:
    """Incremental filter that strips ``<think>...</think>`` blocks across chunk boundaries."""

    def __init__(self, strip_thinking: bool = True) -> None:
        self._strip_thinking = strip_thinking
        self._in_think = False
        self._buf = ""
        self._emitted_visible = False

    def _emit(self, chunk: str) -> str:
        if not chunk:
            return ""
        if not self._emitted_visible:
            chunk = chunk.lstrip()
            if not chunk:
                return ""
            self._emitted_visible = True
        return chunk

    def feed(self, text: str) -> str:
        """Consume a text delta and return only safe visible characters."""
        if not self._strip_thinking:
            return text
        if not text:
            return ""

        self._buf += text
        out: list[str] = []

        while self._buf:
            if not self._in_think:
                lt_idx = self._buf.find("<")
                if lt_idx == -1:
                    emitted = self._emit(self._buf)
                    if emitted:
                        out.append(emitted)
                    self._buf = ""
                    break
                if lt_idx > 0:
                    emitted = self._emit(self._buf[:lt_idx])
                    if emitted:
                        out.append(emitted)
                    self._buf = self._buf[lt_idx:]

                low = self._buf.lower()
                if low.startswith(_OPEN_THINK_TAG):
                    self._buf = self._buf[len(_OPEN_THINK_TAG) :]
                    self._in_think = True
                    continue
                if low.startswith(_CLOSE_THINK_TAG):
                    # Discard stray closing tags appearing outside a <think> block.
                    self._buf = self._buf[len(_CLOSE_THINK_TAG) :]
                    continue
                if len(low) < len(_CLOSE_THINK_TAG) and (
                    _OPEN_THINK_TAG.startswith(low) or _CLOSE_THINK_TAG.startswith(low)
                ):
                    break

                emitted = self._emit("<")
                if emitted:
                    out.append(emitted)
                self._buf = self._buf[1:]
            else:
                close_idx = self._buf.lower().find(_CLOSE_THINK_TAG)
                if close_idx != -1:
                    self._buf = self._buf[close_idx + len(_CLOSE_THINK_TAG) :]
                    self._in_think = False
                    continue
                # Retain at most len("</think>") - 1 trailing chars to detect split close tags.
                keep = len(_CLOSE_THINK_TAG) - 1
                if len(self._buf) > keep:
                    self._buf = self._buf[-keep:]
                break

        return "".join(out)

    def finish(self) -> str:
        """Flush buffered literal text at EOF, discarding any unclosed ``<think>`` block."""
        if not self._strip_thinking:
            return ""
        if self._in_think:
            self._buf = ""
            return ""
        tail = self._emit(self._buf)
        self._buf = ""
        return tail


def _strip_think_text(text: str, *, strip_thinking: bool) -> str:
    if not strip_thinking or not text:
        return text
    flt = _ThinkTagStreamFilter(strip_thinking=True)
    return flt.feed(text) + flt.finish()


class OpenAICompatibleClient:
    """Synchronous ``httpx`` client for OpenAI-compatible ``/v1/chat/completions`` endpoints."""

    def __init__(
        self,
        base_url: str,
        model: str = "qwen4-35b-a3b-ud-iq4_xs",
        *,
        api_key: str | None = None,
        timeout: float = 95.0,
        temperature: float | None = 0.2,
        max_tokens: int | None = 1536,
        max_retries: int = 2,
        backoff_base_s: float = 1.0,
        max_retry_delay_s: float = 30.0,
        strip_thinking: bool = True,
        sleep_fn: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        cleaned_model = model.strip()
        if not cleaned_model:
            raise ValueError("model cho OpenAICompatibleClient không được rỗng.")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries phải là số nguyên >= 0.")
        if (
            isinstance(backoff_base_s, bool)
            or not math.isfinite(backoff_base_s)
            or backoff_base_s < 0
        ):
            raise ValueError("backoff_base_s phải là số hữu hạn >= 0.")
        if (
            isinstance(max_retry_delay_s, bool)
            or not math.isfinite(max_retry_delay_s)
            or max_retry_delay_s <= 0
        ):
            raise ValueError("max_retry_delay_s phải là số hữu hạn lớn hơn 0.")
        if temperature is not None and (
            isinstance(temperature, bool)
            or not math.isfinite(temperature)
            or not (0.0 <= temperature <= 2.0)
        ):
            raise ValueError("temperature phải là số hữu hạn trong khoảng [0, 2].")
        if max_tokens is not None and (
            isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1
        ):
            raise ValueError("max_tokens phải là số nguyên >= 1.")

        self._base_url = validate_http_url(
            base_url,
            name="base_url",
            forbid_credentials_or_query=True,
        )
        self._model = cleaned_model
        self._api_key = api_key.strip() or None if isinstance(api_key, str) else None
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._max_retries = max_retries
        self._backoff_base_s = backoff_base_s
        self._max_retry_delay_s = max_retry_delay_s
        self._strip_thinking = strip_thinking
        self._sleep_fn = sleep_fn

        parsed = urlsplit(self._base_url)
        host = (parsed.hostname or "").lower()
        if (
            self._api_key is not None
            and parsed.scheme.lower() == "http"
            and host not in _LOOPBACK_HOSTS
        ):
            logger.warning(
                "Đang gửi API key qua kết nối HTTP không mã hóa tới %s "
                "(khuyến nghị dùng HTTPS cho endpoint từ xa).",
                host,
            )

        self._client, self._owns_client = build_http_client(
            timeout=timeout,
            transport=transport,
            client=client,
            follow_redirects=False,
        )
        self._closed = False

    @property
    def model_id(self) -> str:
        return f"openai_compat/{self._model}"

    @property
    def cache_params(self) -> dict[str, int | float]:
        params: dict[str, int | float] = {}
        if self._temperature is not None:
            params["temperature"] = self._temperature
        if self._max_tokens is not None:
            params["max_tokens"] = self._max_tokens
        return params

    def close(self) -> None:
        """Close the underlying ``httpx.Client`` if owned by this instance."""
        if not self._closed:
            self._closed = True
            if self._owns_client:
                self._client.close()

    def __enter__(self) -> "OpenAICompatibleClient":
        self._ensure_open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("OpenAICompatibleClient đã được đóng.")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _chat_url(self) -> str:
        path = urlsplit(self._base_url).path.rstrip("/")
        if path.endswith("/chat/completions"):
            return self._base_url
        if path.endswith("/v1"):
            return f"{self._base_url}/chat/completions"
        return f"{self._base_url}/v1/chat/completions"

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
        return min(self._backoff_base_s * (2**attempt), self._max_retry_delay_s)

    def _transport_retry_delay(self, attempt: int) -> float:
        """Return bounded exponential backoff delay for transient transport failures."""
        return min(self._backoff_base_s * (2**attempt), self._max_retry_delay_s)

    def _extract_error_detail(self, raw_error: Any) -> str:
        if isinstance(raw_error, dict):
            msg = raw_error.get("message")
            if isinstance(msg, str) and msg.strip():
                return sanitize_error_detail(msg, secret=self._api_key)
            return sanitize_error_detail(str(raw_error), secret=self._api_key)
        return sanitize_error_detail(str(raw_error), secret=self._api_key)

    def _http_error(self, response: httpx.Response) -> LLMError:
        detail = ""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("error"):
            safe_detail = self._extract_error_detail(payload["error"])
        else:
            detail = response.text or response.reason_phrase or "HTTP error"
            safe_detail = sanitize_error_detail(detail, secret=self._api_key)
        return LLMError(
            f"Lỗi OpenAI-compatible HTTP {response.status_code}: {safe_detail}",
            status_code=response.status_code,
        )

    @staticmethod
    def _parse_tool_calls(raw_calls: Any) -> list[ToolCall]:
        if raw_calls is None:
            return []
        if not isinstance(raw_calls, list):
            raise LLMError("Trường tool_calls từ OpenAI-compatible không phải list.")

        parsed: list[ToolCall] = []
        for item in raw_calls:
            if not isinstance(item, dict):
                raise LLMError("Phần tử tool_calls từ OpenAI-compatible không hợp lệ.")
            fn = item.get("function")
            if not isinstance(fn, dict):
                raise LLMError("tool_call từ OpenAI-compatible thiếu trường function.")
            name = fn.get("name")
            if not isinstance(name, str) or not name.strip():
                raise LLMError("tool_call từ OpenAI-compatible thiếu tên hàm hợp lệ.")

            raw_args = fn.get("arguments", {})
            if raw_args is None:
                raw_args = {}
            elif isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError:
                    raise LLMError(
                        "arguments dạng chuỗi từ OpenAI-compatible không phải JSON."
                    ) from None
            if not isinstance(raw_args, dict):
                raise LLMError(
                    "arguments của tool_call từ OpenAI-compatible phải là JSON object."
                )

            raw_id = item.get("id")
            call_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else None
            parsed.append(ToolCall(name=name.strip(), arguments=raw_args, call_id=call_id))
        return parsed

    def _build_payload(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        if not messages:
            raise LLMError("Danh sách messages không được rỗng.")

        allow_tools = bool(tools)
        used_ids: set[str] = set()
        if allow_tools:
            for msg in messages:
                if msg.role == "assistant":
                    for tc in msg.tool_calls:
                        if isinstance(tc.call_id, str) and tc.call_id.strip():
                            used_ids.add(tc.call_id.strip())

        fallback_idx = 1

        def next_fallback_id() -> str:
            nonlocal fallback_idx
            while True:
                candidate = f"call_{fallback_idx}"
                fallback_idx += 1
                if candidate not in used_ids:
                    used_ids.add(candidate)
                    return candidate

        pending_tool_ids: deque[str] = deque()
        mapped_messages: list[dict[str, Any]] = []

        for msg in messages:
            if msg.role == "tool":
                if not allow_tools:
                    label = (
                        msg.name.strip()
                        if isinstance(msg.name, str) and msg.name.strip()
                        else "tool"
                    )
                    mapped_messages.append(
                        {
                            "role": "user",
                            "content": f"[Kết quả công cụ {label}]: {msg.content}",
                        }
                    )
                    continue

                explicit_id = (
                    msg.tool_call_id.strip() if isinstance(msg.tool_call_id, str) else ""
                )
                if explicit_id:
                    if explicit_id not in pending_tool_ids:
                        raise LLMError(
                            "Message role='tool' có tool_call_id không khớp với lượt "
                            "assistant.tool_calls trước đó."
                        )
                    pending_tool_ids.remove(explicit_id)
                    call_id = explicit_id
                else:
                    if not pending_tool_ids:
                        raise LLMError(
                            "Message role='tool' mồ côi: không có assistant.tool_calls "
                            "tương ứng trước đó."
                        )
                    call_id = pending_tool_ids.popleft()

                entry: dict[str, Any] = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": msg.content,
                }
                if isinstance(msg.name, str) and msg.name.strip():
                    entry["name"] = msg.name.strip()
                mapped_messages.append(entry)
                continue

            if msg.role == "assistant" and msg.tool_calls:
                if not allow_tools:
                    parts: list[str] = []
                    if msg.content:
                        parts.append(msg.content)
                    for tc in msg.tool_calls:
                        args_json = json.dumps(tc.arguments, ensure_ascii=False)
                        parts.append(f"[Đã gọi công cụ {tc.name}({args_json})]")
                    mapped_messages.append({"role": "assistant", "content": "\n".join(parts)})
                    continue

                serialized_calls: list[dict[str, Any]] = []
                for tc in msg.tool_calls:
                    raw_id = tc.call_id.strip() if isinstance(tc.call_id, str) else ""
                    call_id = raw_id or next_fallback_id()
                    pending_tool_ids.append(call_id)
                    serialized_calls.append(
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                    )
                mapped_messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content if msg.content else None,
                        "tool_calls": serialized_calls,
                    }
                )
                continue

            mapped_messages.append({"role": msg.role, "content": msg.content})

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": mapped_messages,
            "stream": stream,
        }
        if self._temperature is not None:
            payload["temperature"] = self._temperature
        if self._max_tokens is not None:
            payload["max_tokens"] = self._max_tokens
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
        return payload

    def _extract_response(self, data: Any) -> tuple[str, list[ToolCall], str]:
        if not isinstance(data, dict):
            raise LLMError("Phản hồi OpenAI-compatible không phải JSON object hợp lệ.")
        err = data.get("error")
        if err is not None and err != "" and err is not False:
            raise LLMError(f"Lỗi từ OpenAI-compatible API: {self._extract_error_detail(err)}")

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMError("OpenAI-compatible không trả về choice nào.")
        first = choices[0]
        if not isinstance(first, dict):
            raise LLMError("Định dạng choice từ OpenAI-compatible không hợp lệ.")

        raw_finish = first.get("finish_reason")
        finish_reason = raw_finish.strip().lower() if isinstance(raw_finish, str) else ""
        if finish_reason in _BLOCKING_FINISH_REASONS:
            raise LLMError(
                f"OpenAI-compatible đã dừng phản hồi (finish_reason={finish_reason})."
            )

        message = first.get("message")
        if not isinstance(message, dict):
            raise LLMError("Choice từ OpenAI-compatible thiếu trường message.")

        raw_content = message.get("content")
        if raw_content is None:
            raw_content = ""
        if not isinstance(raw_content, str):
            raise LLMError("Trường message.content từ OpenAI-compatible phải là chuỗi.")

        text = _strip_think_text(raw_content, strip_thinking=self._strip_thinking)
        tool_calls = self._parse_tool_calls(message.get("tool_calls"))
        raw_model = data.get("model")
        model_name = (
            raw_model if isinstance(raw_model, str) and raw_model.strip() else self._model
        )
        return text, tool_calls, model_name

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        """Send a non-streaming ``/v1/chat/completions`` request with bounded retries."""
        self._ensure_open()
        payload = self._build_payload(messages, tools, stream=False)
        url = self._chat_url()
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
                raise LLMError(
                    f"Lỗi kết nối tới OpenAI-compatible API: {safe_msg}"
                ) from None
            except httpx.HTTPError as exc:
                safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                raise LLMError(
                    f"Lỗi kết nối tới OpenAI-compatible API: {safe_msg}"
                ) from None

            if 300 <= response.status_code < 400:
                raise LLMError(
                    f"Từ chối chuyển hướng HTTP {response.status_code} "
                    "từ OpenAI-compatible endpoint.",
                    status_code=response.status_code,
                )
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
        except ValueError:
            raise LLMError(
                "Phản hồi từ OpenAI-compatible không phải JSON hợp lệ."
            ) from None

        text, tool_calls, model_name = self._extract_response(data)
        raw_usage = data.get("usage")
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        raw_details = usage.get("completion_tokens_details")
        details = raw_details if isinstance(raw_details, dict) else {}

        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            latency_s=time.perf_counter() - t0,
            input_tokens=optional_int(usage.get("prompt_tokens")),
            output_tokens=optional_int(usage.get("completion_tokens")),
            model=model_name,
            thinking_tokens=optional_int(details.get("reasoning_tokens")),
        )

    def _flush_sse_event(self, data_lines: list[str]) -> tuple[bool, list[str], bool]:
        if not data_lines:
            return False, [], False
        raw_data = "\n".join(data_lines).strip()
        data_lines.clear()
        if not raw_data:
            return False, [], False
        if raw_data == "[DONE]":
            return True, [], False
        try:
            payload = json.loads(raw_data)
        except ValueError:
            raise LLMError(
                "Dữ liệu SSE từ OpenAI-compatible không phải JSON hợp lệ."
            ) from None
        if not isinstance(payload, dict):
            raise LLMError("Sự kiện SSE từ OpenAI-compatible không phải JSON object.")

        # Check inline error frames before inspecting choices.
        err = payload.get("error")
        if err is not None and err != "" and err is not False:
            raise LLMError(
                f"Lỗi stream từ OpenAI-compatible API: {self._extract_error_detail(err)}"
            )

        choices = payload.get("choices")
        if choices is None or choices == []:
            return False, [], False
        if not isinstance(choices, list):
            raise LLMError("Trường choices từ OpenAI-compatible SSE không phải list.")

        first = choices[0]
        if not isinstance(first, dict):
            raise LLMError("Định dạng choice trong SSE không hợp lệ.")

        raw_finish = first.get("finish_reason")
        finish_reason = raw_finish.strip().lower() if isinstance(raw_finish, str) else ""
        if finish_reason in _BLOCKING_FINISH_REASONS:
            raise LLMError(
                f"OpenAI-compatible đã dừng stream (finish_reason={finish_reason})."
            )
        saw_finish = bool(finish_reason)

        texts: list[str] = []
        delta = first.get("delta")
        if delta is not None:
            if not isinstance(delta, dict):
                raise LLMError("Trường delta trong SSE không hợp lệ.")
            content = delta.get("content")
            if content is None:
                pass
            elif isinstance(content, str):
                if content:
                    texts.append(content)
            else:
                raise LLMError("Trường delta.content trong SSE phải là chuỗi.")

        return False, texts, saw_finish

    def stream(self, messages: list[Message]) -> Iterator[str]:
        """Yield visible text deltas from OpenAI-compatible SSE chat completions."""
        # Validate eagerly so caller errors fail before HTTP 200 streaming headers are sent.
        self._ensure_open()
        payload = self._build_payload(messages, tools=None, stream=True)
        return self._iter_stream(payload)

    def _iter_stream(self, payload: dict[str, Any]) -> Iterator[str]:
        url = self._chat_url()

        for attempt in range(self._max_retries + 1):
            delay: float | None = None
            yielded_any = False
            saw_done = False
            saw_finish_reason = False
            think_filter = _ThinkTagStreamFilter(strip_thinking=self._strip_thinking)
            try:
                with self._client.stream(
                    "POST",
                    url,
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if 300 <= response.status_code < 400:
                        raise LLMError(
                            f"Từ chối chuyển hướng HTTP {response.status_code} "
                            "từ OpenAI-compatible endpoint.",
                            status_code=response.status_code,
                        )
                    if (
                        response.status_code in _RETRYABLE_STATUS_CODES
                        and attempt < self._max_retries
                    ):
                        response.read()
                        delay = self._retry_delay(response, attempt)
                        if delay is None:
                            raise self._http_error(response)
                    elif response.is_error:
                        try:
                            response.read()
                        except httpx.HTTPError as exc:
                            detail = str(exc).strip() or response.reason_phrase or "HTTP error"
                            safe_msg = sanitize_error_detail(detail, secret=self._api_key)
                            raise LLMError(
                                f"Lỗi OpenAI-compatible HTTP {response.status_code}: {safe_msg}",
                                status_code=response.status_code,
                            ) from None
                        raise self._http_error(response)
                    else:
                        data_lines: list[str] = []
                        for line in response.iter_lines():
                            if not line.strip():
                                done, chunks, saw_finish = self._flush_sse_event(data_lines)
                                saw_finish_reason = saw_finish_reason or saw_finish
                                for chunk in chunks:
                                    visible = think_filter.feed(chunk)
                                    if visible:
                                        yielded_any = True
                                        yield visible
                                if done:
                                    saw_done = True
                                    tail = think_filter.finish()
                                    if tail:
                                        yielded_any = True
                                        yield tail
                                    return
                                continue
                            if line.startswith(":"):
                                continue
                            if line.startswith("data: "):
                                data_lines.append(line[6:])
                            elif line.startswith("data:"):
                                data_lines.append(line[5:])

                        done, chunks, saw_finish = self._flush_sse_event(data_lines)
                        saw_done = saw_done or done
                        saw_finish_reason = saw_finish_reason or saw_finish
                        for chunk in chunks:
                            visible = think_filter.feed(chunk)
                            if visible:
                                yielded_any = True
                                yield visible
                        if not saw_done and not saw_finish_reason:
                            raise LLMError(
                                "Stream từ OpenAI-compatible kết thúc sớm "
                                "(thiếu [DONE] và finish_reason)."
                            )
                        tail = think_filter.finish()
                        if tail:
                            yielded_any = True
                            yield tail
                        return
            except _RETRYABLE_TRANSPORT_ERRORS as exc:
                if not yielded_any and attempt < self._max_retries:
                    delay = self._transport_retry_delay(attempt)
                else:
                    safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                    # Do not chain the raw httpx error: its request headers contain the API key.
                    raise LLMError(
                        f"Lỗi stream từ OpenAI-compatible API: {safe_msg}"
                    ) from None
            except httpx.HTTPError as exc:
                safe_msg = sanitize_error_detail(str(exc), secret=self._api_key)
                raise LLMError(
                    f"Lỗi stream từ OpenAI-compatible API: {safe_msg}"
                ) from None

            if delay is None:
                raise LLMError(
                    "Không thể xác định thời gian chờ retry cho OpenAI-compatible."
                )
            # Sleep only after the streaming response context has been released.
            self._sleep_fn(delay)
