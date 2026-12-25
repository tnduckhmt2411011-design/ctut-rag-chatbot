import math
import re
from collections.abc import Iterator, Sequence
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
    call_id: str | None = None


@dataclass(slots=True)
class Message:
    """Normalized chat message shared across LLM backends."""

    role: Role
    content: str
    name: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None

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


_BEARER_RE = re.compile(r"(?i)\bBearer\s+\S+")


def validate_http_url(
    url: str,
    *,
    name: str = "base_url",
    forbid_credentials_or_query: bool = False,
) -> str:
    """Validate an HTTP(S) base URL and return it without a trailing slash."""
    raw_stripped = url.strip()
    cleaned = raw_stripped.rstrip("/")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} phải là URL http:// hoặc https:// hợp lệ: {url!r}")
    if forbid_credentials_or_query:
        has_userinfo = (
            parsed.username is not None
            or parsed.password is not None
            or "@" in parsed.netloc
        )
        has_query_or_frag = bool(
            parsed.query or parsed.fragment or "?" in raw_stripped or "#" in raw_stripped
        )
        if has_userinfo or has_query_or_frag:
            raise ValueError(
                f"{name} không được chứa thông tin xác thực, query hoặc fragment."
            )
    return cleaned


def optional_int(value: Any) -> int | None:
    """Return ``value`` if it is a non-boolean ``int``, otherwise ``None``."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def sanitize_error_detail(
    text: str,
    *,
    secret: str | None = None,
    secrets: Sequence[str | None] | None = None,
    max_len: int = 300,
) -> str:
    """Trim error snippets to a safe length and strip Bearer tokens and secret substrings."""
    cleaned = " ".join(text.split())
    candidates: list[str] = []
    if secret:
        candidates.append(secret)
    if secrets:
        candidates.extend(item for item in secrets if item)
    for item in sorted(set(candidates), key=len, reverse=True):
        cleaned = cleaned.replace(item, "[REDACTED]")
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    if len(cleaned) > max_len:
        return f"{cleaned[:max_len]}..."
    return cleaned


def build_http_client(
    *,
    timeout: float,
    transport: httpx.BaseTransport | None,
    client: httpx.Client | None,
    follow_redirects: bool = False,
) -> tuple[httpx.Client, bool]:
    """Build or wrap an ``httpx.Client`` and report ownership for ``close()``."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout phải là số hữu hạn lớn hơn 0.")
    if client is not None:
        return client, False
    return (
        httpx.Client(
            timeout=timeout,
            transport=transport,
            follow_redirects=follow_redirects,
        ),
        True,
    )


def make_client(settings: Settings, backend: str | None = None) -> LLMClient:
    """Instantiate the configured LLM client (``gemini``, ``ollama``, or ``openai_compat``)."""
    selected = (backend if backend is not None else settings.llm_backend).strip().lower()
    if selected == "gemini":
        if not settings.gemini_api_key:
            raise LLMError("Thiếu GEMINI_API_KEY trong cấu hình để khởi tạo GeminiClient.")
        from ctut_rag.llm.gemini import GeminiClient

        return GeminiClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            temperature=settings.gemini_temperature,
        )
    if selected == "ollama":
        from ctut_rag.llm.ollama import OllamaClient

        return OllamaClient(base_url=settings.ollama_url, model=settings.ollama_model)
    if selected == "openai_compat":
        base_url = (
            settings.openai_compat_url.strip()
            if isinstance(settings.openai_compat_url, str)
            else ""
        )
        if not base_url:
            raise LLMError(
                "Thiếu OPENAI_COMPAT_URL trong cấu hình để khởi tạo OpenAICompatibleClient."
            )
        model = (
            settings.openai_compat_model.strip()
            if isinstance(settings.openai_compat_model, str)
            else ""
        )
        if not model:
            raise LLMError(
                "Thiếu OPENAI_COMPAT_MODEL trong cấu hình để khởi tạo OpenAICompatibleClient."
            )
        from ctut_rag.llm.openai_compat import OpenAICompatibleClient

        return OpenAICompatibleClient(
            base_url=base_url,
            model=model,
            api_key=settings.openai_compat_api_key,
            timeout=settings.openai_compat_timeout,
            temperature=settings.openai_compat_temperature,
            max_tokens=settings.openai_compat_max_tokens,
        )
    raise ValueError(f"LLM backend không được hỗ trợ: {selected!r}")
