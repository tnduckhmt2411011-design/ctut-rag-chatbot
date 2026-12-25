from pathlib import Path

import pytest
from pydantic import ValidationError

from ctut_rag.config import Settings

ENV_KEYS = (
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_TEMPERATURE",
    "QDRANT_URL",
    "INDEX_DIR",
    "EMBED_MODEL",
    "RERANK_MODEL",
    "LLM_BACKEND",
    "OLLAMA_URL",
    "OLLAMA_MODEL",
    "OPENAI_COMPAT_URL",
    "OPENAI_COMPAT_API_KEY",
    "OPENAI_COMPAT_MODEL",
    "OPENAI_COMPAT_TEMPERATURE",
    "OPENAI_COMPAT_MAX_TOKENS",
    "OPENAI_COMPAT_TIMEOUT",
    "RERANK_CANDIDATES",
    "MIN_SCORE",
    "TORCH_THREADS",
    "LOG_CONSENT",
    "TRUST_PROXY",
    "TRUSTED_PROXY_HOPS",
    "RATE_LIMIT_RPM",
    "DAILY_CHAT_LIMIT",
    "HF_TOKEN",
    "HF_DATASET_REPO",
    "HF_INDEX_PREFIX",
    "HF_FEEDBACK_PREFIX",
    "FEEDBACK_FLUSH_INTERVAL_S",
    "FEEDBACK_FLUSH_BATCH_SIZE",
    "WARMUP_MODELS_ON_STARTUP",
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


def test_openai_compat_settings_defaults_env_override_and_env_example(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_settings_env(monkeypatch)

    defaults = Settings(_env_file=None)
    assert defaults.llm_backend == "gemini"
    assert defaults.openai_compat_url is None
    assert defaults.openai_compat_api_key is None
    assert defaults.openai_compat_model == "qwen4-35b-a3b-ud-iq4_xs"
    assert defaults.openai_compat_temperature == 0.2
    assert defaults.openai_compat_max_tokens == 1536
    assert defaults.openai_compat_timeout == 95.0

    monkeypatch.setenv("LLM_BACKEND", "openai_compat")
    monkeypatch.setenv("OPENAI_COMPAT_URL", "https://colab.example.com/v1")
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "oc-env-key-123")
    monkeypatch.setenv("OPENAI_COMPAT_MODEL", "qwen4-custom")
    monkeypatch.setenv("OPENAI_COMPAT_TEMPERATURE", "0.5")
    monkeypatch.setenv("OPENAI_COMPAT_MAX_TOKENS", "2048")
    monkeypatch.setenv("OPENAI_COMPAT_TIMEOUT", "120.5")

    overridden = Settings(_env_file=None)
    assert overridden.llm_backend == "openai_compat"
    assert overridden.openai_compat_url == "https://colab.example.com/v1"
    assert overridden.openai_compat_api_key == "oc-env-key-123"
    assert overridden.openai_compat_model == "qwen4-custom"
    assert overridden.openai_compat_temperature == 0.5
    assert overridden.openai_compat_max_tokens == 2048
    assert overridden.openai_compat_timeout == 120.5

    _clear_settings_env(monkeypatch)
    from_example = Settings(_env_file=Path(".env.example"))
    assert from_example.llm_backend == "gemini"
    assert from_example.openai_compat_url is None
    assert from_example.openai_compat_api_key is None
    assert from_example.openai_compat_model == "qwen4-35b-a3b-ud-iq4_xs"
    assert from_example.openai_compat_temperature == 0.2
    assert from_example.openai_compat_max_tokens == 1536
    assert from_example.openai_compat_timeout == 95.0


def test_openai_compat_settings_reject_booleans_and_normalize_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_settings_env(monkeypatch)

    invalid_cases: list[dict[str, object]] = [
        {"openai_compat_temperature": True},
        {"openai_compat_max_tokens": False},
        {"openai_compat_timeout": True},
        {"openai_compat_temperature": 2.5},
        {"openai_compat_temperature": float("nan")},
        {"openai_compat_max_tokens": 0},
        {"openai_compat_timeout": 0.0},
        {"openai_compat_model": "   "},
    ]
    for kwargs in invalid_cases:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]

    for raw_max_tokens in ("", "   ", "none", "NONE"):
        cfg = Settings(_env_file=None, openai_compat_max_tokens=raw_max_tokens)  # type: ignore[arg-type]
        assert cfg.openai_compat_max_tokens is None

    for raw_temp in ("none", "NONE"):
        cfg = Settings(_env_file=None, openai_compat_temperature=raw_temp)  # type: ignore[arg-type]
        assert cfg.openai_compat_temperature is None

    cfg_blank = Settings(
        _env_file=None,
        openai_compat_url="   ",
        openai_compat_api_key="   ",
        openai_compat_model="  my-model  ",
    )
    assert cfg_blank.openai_compat_url is None
    assert cfg_blank.openai_compat_api_key is None
    assert cfg_blank.openai_compat_model == "my-model"


def test_gemini_temperature_defaults_override_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_settings_env(monkeypatch)

    defaults = Settings(_env_file=None)
    assert defaults.gemini_temperature == 0.0

    monkeypatch.setenv("GEMINI_TEMPERATURE", "0.3")
    overridden = Settings(_env_file=None)
    assert overridden.gemini_temperature == 0.3

    for raw_temp in ("none", "NONE"):
        monkeypatch.setenv("GEMINI_TEMPERATURE", raw_temp)
        assert Settings(_env_file=None).gemini_temperature is None

    monkeypatch.setenv("GEMINI_TEMPERATURE", "")
    assert Settings(_env_file=None).gemini_temperature == 0.0

    _clear_settings_env(monkeypatch)
    for bad_val in (True, False, -0.1, 2.5, float("nan"), float("inf"), "   "):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, gemini_temperature=bad_val)  # type: ignore[arg-type]

    from_example = Settings(_env_file=Path(".env.example"))
    assert from_example.gemini_temperature == 0.0


def test_quota_and_proxy_settings_defaults_override_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_settings_env(monkeypatch)
    defaults = Settings(_env_file=None)
    assert defaults.rate_limit_rpm == 20
    assert defaults.daily_chat_limit == 400
    assert defaults.trusted_proxy_hops == 0

    monkeypatch.setenv("RATE_LIMIT_RPM", "45")
    monkeypatch.setenv("DAILY_CHAT_LIMIT", "0")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    overridden = Settings(_env_file=None)
    assert overridden.rate_limit_rpm == 45
    assert overridden.daily_chat_limit == 0
    assert overridden.trusted_proxy_hops == 2

    _clear_settings_env(monkeypatch)
    for bad_kwargs in (
        {"rate_limit_rpm": 0},
        {"rate_limit_rpm": True},
        {"daily_chat_limit": -1},
        {"daily_chat_limit": False},
        {"trusted_proxy_hops": -1},
        {"trusted_proxy_hops": True},
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **bad_kwargs)  # type: ignore[arg-type]

    from_example = Settings(_env_file=Path(".env.example"))
    assert from_example.rate_limit_rpm == 20
    assert from_example.daily_chat_limit == 400
    assert from_example.trusted_proxy_hops == 0


def test_hf_storage_settings_defaults_override_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_settings_env(monkeypatch)
    defaults = Settings(_env_file=None)
    assert defaults.hf_token is None
    assert defaults.hf_dataset_repo is None
    assert defaults.hf_index_prefix == "index"
    assert defaults.hf_feedback_prefix == "feedback"
    assert defaults.feedback_flush_interval_s == 30.0
    assert defaults.feedback_flush_batch_size == 10
    assert defaults.warmup_models_on_startup is False

    monkeypatch.setenv("HF_TOKEN", "hf_testtoken123")
    monkeypatch.setenv("HF_DATASET_REPO", "ctut-user/ctut-rag-beta-data")
    monkeypatch.setenv("HF_INDEX_PREFIX", "/v1/index/")
    monkeypatch.setenv("HF_FEEDBACK_PREFIX", "beta/feedback")
    monkeypatch.setenv("FEEDBACK_FLUSH_INTERVAL_S", "45.5")
    monkeypatch.setenv("FEEDBACK_FLUSH_BATCH_SIZE", "5")
    monkeypatch.setenv("WARMUP_MODELS_ON_STARTUP", "true")
    overridden = Settings(_env_file=None)
    assert overridden.hf_token == "hf_testtoken123"
    assert overridden.hf_dataset_repo == "ctut-user/ctut-rag-beta-data"
    assert overridden.hf_index_prefix == "v1/index"
    assert overridden.hf_feedback_prefix == "beta/feedback"
    assert overridden.feedback_flush_interval_s == 45.5
    assert overridden.feedback_flush_batch_size == 5
    assert overridden.warmup_models_on_startup is True

    _clear_settings_env(monkeypatch)
    for bad_kwargs in (
        {"hf_dataset_repo": "only-one-segment"},
        {"hf_dataset_repo": "a/b/c"},
        {"hf_dataset_repo": "owner/../evil"},
        {"hf_dataset_repo": "owner/repo?token=x"},
        {"hf_index_prefix": "../escape"},
        {"hf_index_prefix": "a/../b"},
        {"hf_index_prefix": "///"},
        {"hf_feedback_prefix": "bad prefix"},
        {"feedback_flush_interval_s": 0.0},
        {"feedback_flush_interval_s": True},
        {"feedback_flush_batch_size": 0},
        {"feedback_flush_batch_size": False},
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **bad_kwargs)  # type: ignore[arg-type]

    cfg_blank = Settings(_env_file=None, hf_token="   ", hf_dataset_repo="  ")
    assert cfg_blank.hf_token is None
    assert cfg_blank.hf_dataset_repo is None
