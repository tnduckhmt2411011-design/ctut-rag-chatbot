from pathlib import Path

import pytest
from pydantic import ValidationError

from ctut_rag.config import Settings

ENV_KEYS = (
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "QDRANT_URL",
    "INDEX_DIR",
    "EMBED_MODEL",
    "LLM_BACKEND",
    "OLLAMA_URL",
    "OLLAMA_MODEL",
    "RERANK_CANDIDATES",
    "MIN_SCORE",
    "LOG_CONSENT",
    "ADMIN_TOKEN",
)


def _clear_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_default_settings_use_local_qdrant_and_disable_log_consent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_settings_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.qdrant_url == "data/index/qdrant"
    assert settings.index_dir == Path("data/index")
    assert settings.llm_backend == "gemini"
    assert settings.ollama_url == "http://localhost:11434"
    assert settings.ollama_model == "qwen2.5:7b-instruct"
    assert settings.rerank_candidates == 30
    assert settings.min_score == 0.35
    assert settings.log_consent is False
    assert settings.gemini_api_key is None
    assert settings.admin_token is None


def test_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("QDRANT_URL", ":memory:")
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setenv("RERANK_CANDIDATES", "15")

    settings = Settings(_env_file=None)

    assert settings.qdrant_url == ":memory:"
    assert settings.llm_backend == "ollama"
    assert settings.rerank_candidates == 15


def test_settings_rejects_invalid_llm_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("LLM_BACKEND", "invalid")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
