import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

import httpx

from ctut_rag.config import Settings

Role = Literal["system", "user", "assistant", "tool"]
_VALID_ROLES = frozenset({"system", "user", "assistant", "tool"})


class LLMError(Exception):
    """Raised when an LLM backend request fails or returns an invalid response."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class ToolSpec:
    """JSON-schema definition for a callable tool exposed to the LLM."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(slots=True)
class ToolCall:
    """Single structured function call emitted by an LLM."""

    name: str
    arguments: dict[str, Any]
    thought_signature: str | None = None


@dataclass(slots=True)
class Message:
    """Normalized chat message shared across LLM backends."""

    role: Role
    content: str
    name: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.role not in _VALID_ROLES:
            raise ValueError(f"Vai trò message không hợp lệ: {self.role!r}")


@dataclass(slots=True)
class LLMResponse:
    """Normalized completion payload returned by ``LLMClient.generate``."""

    text: str
    tool_calls: list[ToolCall]
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    model: str
    thinking_tokens: int | None = None


@runtime_checkable
class LLMClient(Protocol):
    """Unified synchronous interface for API and local LLM backends."""

    @property
    def model_id(self) -> str: ...

    def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse: ...

    def stream(self, messages: list[Message]) -> Iterator[str]: ...


def validate_http_url(url: str, *, name: str = "base_url") -> str:
    """Validate an HTTP(S) base URL and return it without a trailing slash."""
    cleaned = url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} phải là URL http:// hoặc https:// hợp lệ: {url!r}")
    return cleaned


def optional_int(value: Any) -> int | None:
    """Return ``value`` if it is a non-boolean ``int``, otherwise ``None``."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def sanitize_error_detail(text: str, *, secret: str | None = None, max_len: int = 300) -> str:
    """Trim error snippets to a safe length and strip any secret substring."""
    cleaned = " ".join(text.split())
    if secret:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    if len(cleaned) > max_len:
        return f"{cleaned[:max_len]}..."
    return cleaned


def build_http_client(
    *,
    timeout: float,
    transport: httpx.BaseTransport | None,
    client: httpx.Client | None,
) -> tuple[httpx.Client, bool]:
    """Build or wrap an ``httpx.Client`` and report ownership for ``close()``."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout phải là số hữu hạn lớn hơn 0.")
    if client is not None:
        return client, False
    return httpx.Client(timeout=timeout, transport=transport), True


def make_client(settings: Settings, backend: str | None = None) -> LLMClient:
    """Instantiate the configured LLM client (``gemini`` or ``ollama``)."""
    selected = (backend if backend is not None else settings.llm_backend).strip().lower()
    if selected == "gemini":
        if not settings.gemini_api_key:
            raise LLMError("Thiếu GEMINI_API_KEY trong cấu hình để khởi tạo GeminiClient.")
        from ctut_rag.llm.gemini import GeminiClient

        return GeminiClient(api_key=settings.gemini_api_key, model=settings.gemini_model)
    if selected == "ollama":
        from ctut_rag.llm.ollama import OllamaClient

        return OllamaClient(base_url=settings.ollama_url, model=settings.ollama_model)
    raise ValueError(f"LLM backend không được hỗ trợ: {selected!r}")
