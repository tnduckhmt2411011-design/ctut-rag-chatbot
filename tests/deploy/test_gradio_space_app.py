import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

APP_FILE = Path("deploy/hf_space_gradio/app.py")


def _load_gradio_app_module() -> ModuleType:
    if not APP_FILE.is_file():
        raise FileNotFoundError(f"Thiếu file wrapper: {APP_FILE}")
    spec = importlib.util.spec_from_file_location("ctut_gradio_space_app", APP_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_stub_gradio(*, accept_ssr_mode: bool) -> tuple[Any, dict[str, Any]]:
    state: dict[str, Any] = {
        "blocks_kwargs": None,
        "button_click_fn": None,
        "queued": False,
        "mount_path": None,
        "mount_kwargs": None,
        "mounted_app": None,
    }

    class _FakeBlocks:
        def __init__(self, **kwargs: Any) -> None:
            state["blocks_kwargs"] = kwargs

        def __enter__(self) -> "_FakeBlocks":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def queue(self) -> "_FakeBlocks":
            state["queued"] = True
            return self

    class _FakeButton:
        def __init__(self, label: str, **kwargs: Any) -> None:
            del label, kwargs

        def click(self, *, fn: Any, outputs: Any = None, **kwargs: Any) -> None:
            del outputs, kwargs
            state["button_click_fn"] = fn

    class _FakeTextbox:
        def __init__(self, **kwargs: Any) -> None:
            del kwargs

    class _FakeMarkdown:
        def __init__(self, text: str) -> None:
            del text

    if accept_ssr_mode:

        def mount_gradio_app(
            app: Any,
            blocks: Any,
            path: str,
            ssr_mode: bool = True,
        ) -> Any:
            state["mounted_app"] = app
            state["mount_path"] = path
            state["mount_kwargs"] = {"ssr_mode": ssr_mode}
            state["mounted_blocks"] = blocks
            return app

    else:

        def mount_gradio_app(app: Any, blocks: Any, path: str) -> Any:
            state["mounted_app"] = app
            state["mount_path"] = path
            state["mount_kwargs"] = {}
            state["mounted_blocks"] = blocks
            return app

    fake_gr = SimpleNamespace(
        Blocks=_FakeBlocks,
        Markdown=_FakeMarkdown,
        Textbox=_FakeTextbox,
        Button=_FakeButton,
        mount_gradio_app=mount_gradio_app,
    )
    return fake_gr, state


def test_import_has_no_environ_or_sys_path_side_effects() -> None:
    env_before = dict(os.environ)
    path_before = list(sys.path)
    mod = _load_gradio_app_module()
    assert dict(os.environ) == env_before
    assert list(sys.path) == path_before
    assert callable(mod.zerogpu_status_probe)


def test_apply_default_env_and_ensure_src_and_port(tmp_path: Path) -> None:
    mod = _load_gradio_app_module()

    env: dict[str, str] = {"HF_HOME": "/custom/hf", "TORCH_THREADS": "4", "INDEX_DIR": "   "}
    mod.apply_default_env(env, app_dir=tmp_path)
    assert env["HF_HOME"] == "/custom/hf"
    assert env["TORCH_THREADS"] == "4"
    assert env["GRADIO_SSR_MODE"] == "false"
    assert env["QDRANT_URL"] == ":memory:"
    assert env["TRUST_PROXY"] == "true"
    assert env["TRUSTED_PROXY_HOPS"] == "1"
    assert env["WARMUP_MODELS_ON_STARTUP"] == "true"
    assert env["LOG_CONSENT"] == "false"
    assert Path(env["INDEX_DIR"]).is_absolute()
    assert env["INDEX_DIR"] == str(tmp_path.resolve() / "data" / "index")

    fake_path: list[str] = []
    # Missing src/ must NOT be added.
    assert mod.ensure_src_on_path(tmp_path, path_list=fake_path) is None
    assert fake_path == []
    # Existing src/ is inserted once at index 0.
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    assert mod.ensure_src_on_path(tmp_path, path_list=fake_path) == src_dir
    assert fake_path == [str(src_dir)]
    assert mod.ensure_src_on_path(tmp_path, path_list=fake_path) == src_dir
    assert fake_path == [str(src_dir)]

    assert mod.resolve_server_port({}) == 7860
    assert mod.resolve_server_port({"PORT": "8000"}) == 8000
    assert mod.resolve_server_port({"PORT": "8000", "GRADIO_SERVER_PORT": "7861"}) == 7861
    assert mod.resolve_server_port({"GRADIO_SERVER_PORT": "   ", "PORT": "8001"}) == 8001
    assert mod.resolve_server_port({"GRADIO_SERVER_PORT": "not-a-port"}) == 7860


def test_build_gradio_space_app_mount_ssr_and_fresh_create_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_gradio_app_module()
    from ctut_rag.api import main as api_main

    # Gradio 6 style (no ssr_mode parameter) + dynamic CORS_ORIGINS from fresh create_app().
    # Explicitly save/restore default env keys (MonkeyPatch.delenv is a no-op for unset keys).
    default_env_keys = (
        "GRADIO_SSR_MODE",
        "QDRANT_URL",
        "TORCH_THREADS",
        "TRUST_PROXY",
        "TRUSTED_PROXY_HOPS",
        "WARMUP_MODELS_ON_STARTUP",
        "LOG_CONSENT",
    )
    saved_env = {k: os.environ.get(k) for k in default_env_keys}
    monkeypatch.setenv("CORS_ORIGINS", "https://ctut-beta.vercel.app")
    monkeypatch.setenv("INDEX_DIR", str(tmp_path / "idx"))
    gr_v6, state_v6 = _make_stub_gradio(accept_ssr_mode=False)
    try:
        for env_key in default_env_keys:
            os.environ.pop(env_key, None)
        built_v6 = mod.build_gradio_space_app(
            gradio_module=gr_v6,
            spaces_module=None,
            app_dir=tmp_path,
        )
    finally:
        for env_key, prev in saved_env.items():
            if prev is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = prev
    for env_key, prev in saved_env.items():
        assert os.environ.get(env_key) == prev
    assert built_v6 is not api_main.app
    assert isinstance(built_v6, FastAPI)
    assert state_v6["mount_path"] == "/gradio"
    assert state_v6["mount_kwargs"] == {}
    assert state_v6["queued"] is True
    assert state_v6["blocks_kwargs"] == {"title": "CTUT RAG Chatbot API"}
    assert callable(state_v6["button_click_fn"])
    assert built_v6.state.feedback_path == tmp_path / "feedback.jsonl"

    client = TestClient(built_v6)
    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200
    preflight = client.options(
        "/chat",
        headers={
            "Origin": "https://ctut-beta.vercel.app",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.headers.get("access-control-allow-origin") == "https://ctut-beta.vercel.app"

    # Gradio 5 style (explicit ssr_mode parameter) passes ssr_mode=False.
    gr_v5, state_v5 = _make_stub_gradio(accept_ssr_mode=True)
    decorated_calls: list[Any] = []

    class _FakeSpaces:
        @staticmethod
        def GPU(fn: Any) -> Any:
            decorated_calls.append(fn)
            return fn

    mod.build_gradio_space_app(
        fastapi_app=FastAPI(),
        gradio_module=gr_v5,
        spaces_module=_FakeSpaces(),
        environ={},
        app_dir=tmp_path,
    )
    assert state_v5["mount_kwargs"] == {"ssr_mode": False}
    assert len(decorated_calls) == 1
    assert decorated_calls[0] is mod._zerogpu_status_text


def test_report_zerogpu_startup_only_when_enabled_and_safe_on_error() -> None:
    mod = _load_gradio_app_module()
    calls: list[str] = []

    class _OkClient:
        @staticmethod
        def startup_report() -> None:
            calls.append("reported")

    ok_spaces = SimpleNamespace(zero=SimpleNamespace(client=_OkClient()))
    assert mod.report_zerogpu_startup(spaces_module=ok_spaces, environ={}) is False
    assert calls == []
    assert (
        mod.report_zerogpu_startup(
            spaces_module=ok_spaces,
            environ={"SPACES_ZERO_GPU": "true"},
        )
        is True
    )
    assert (
        mod.report_zerogpu_startup(
            spaces_module=ok_spaces,
            environ={"SPACES_ZERO_GPU": "1"},
        )
        is True
    )
    assert calls == ["reported", "reported"]

    class _BoomClient:
        @staticmethod
        def startup_report() -> None:
            raise RuntimeError("boom")

    boom_spaces = SimpleNamespace(zero=SimpleNamespace(client=_BoomClient()))
    assert (
        mod.report_zerogpu_startup(
            spaces_module=boom_spaces,
            environ={"SPACES_ZERO_GPU": "true"},
        )
        is False
    )
    assert (
        mod.report_zerogpu_startup(
            spaces_module=None,
            environ={"SPACES_ZERO_GPU": "true"},
        )
        is False
    )
