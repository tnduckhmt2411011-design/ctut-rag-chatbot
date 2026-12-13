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
    "RERANK_MODEL",
    "LLM_BACKEND",
    "OLLAMA_URL",
    "OLLAMA_MODEL",
    "RERANK_CANDIDATES",
    "MIN_SCORE",
    "TORCH_THREADS",
    "LOG_CONSENT",
    "TRUST_PROXY",
    "ADMIN_TOKEN",
    "CORS_ORIGINS",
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
    assert settings.embed_model == "intfloat/multilingual-e5-small"
    assert settings.rerank_model == "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.llm_backend == "gemini"
    assert settings.ollama_url == "http://localhost:11434"
    assert settings.ollama_model == "qwen2.5:7b-instruct"
    assert settings.rerank_candidates == 15
    assert settings.min_score == 0.05
    assert settings.torch_threads == 4
    assert settings.log_consent is False
    assert settings.trust_proxy is False
    assert settings.gemini_api_key is None
    assert settings.admin_token is None
    assert settings.cors_origin_list() == ["http://localhost:3000", "http://127.0.0.1:3000"]


def test_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("QDRANT_URL", ":memory:")
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setenv("RERANK_CANDIDATES", "20")
    monkeypatch.setenv("TRUST_PROXY", "true")

    settings = Settings(_env_file=None)

    assert settings.qdrant_url == ":memory:"
    assert settings.llm_backend == "ollama"
    assert settings.rerank_candidates == 20
    assert settings.trust_proxy is True


def test_settings_rejects_invalid_llm_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("LLM_BACKEND", "invalid")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_env_example_loads_blank_secrets_as_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)

    settings = Settings(_env_file=Path(".env.example"))

    assert settings.gemini_api_key is None
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.admin_token is None
    assert settings.cors_origin_list() == ["http://localhost:3000", "http://127.0.0.1:3000"]


def test_whitespace_only_secrets_normalized_to_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    monkeypatch.setenv("ADMIN_TOKEN", " \t ")

    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is None
    assert settings.admin_token is None
    assert settings.cors_origin_list() == ["http://localhost:3000", "http://127.0.0.1:3000"]


@pytest.mark.parametrize(
    ("env_var", "value"),
    [
        ("RERANK_CANDIDATES", "0"),
        ("RERANK_CANDIDATES", "-2"),
        ("TORCH_THREADS", "0"),
        ("MIN_SCORE", "-0.1"),
        ("MIN_SCORE", "1.5"),
        ("MIN_SCORE", "35"),
        ("MIN_SCORE", "nan"),
    ],
)
def test_invalid_rerank_candidates_and_min_score_bounds_rejected(
    monkeypatch: pytest.MonkeyPatch,
    env_var: str,
    value: str,
) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv(env_var, value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("raw_val", ["   ", "none", "NONE"])
def test_rerank_model_none_and_blank_normalized(
    monkeypatch: pytest.MonkeyPatch,
    raw_val: str,
) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("RERANK_MODEL", raw_val)
    settings = Settings(_env_file=None)
    assert settings.rerank_model is None
    assert Settings(_env_file=None, rerank_model="").rerank_model is None


def test_cors_origins_env_override_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv(
        "CORS_ORIGINS",
        " https://a.example/ , https://b.example , https://a.example , ",
    )
    settings = Settings(_env_file=None)
    assert settings.cors_origin_list() == ["https://a.example", "https://b.example"]
