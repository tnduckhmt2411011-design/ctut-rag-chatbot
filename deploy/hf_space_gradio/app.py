"""Hugging Face Spaces (Gradio 6.34.0 + ZeroGPU Free) wrapper around CTUT RAG FastAPI."""

from __future__ import annotations

import inspect
import logging
import os
import sys
import tempfile
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

# ZeroGPU requires `spaces` to be imported at module top-level before torch/CUDA initializes.
try:
    import spaces
except ImportError:
    spaces = None

logger = logging.getLogger(__name__)
_UNSET: Any = object()
_APP_DIR = Path(__file__).resolve().parent


def _zerogpu_status_text() -> str:
    return "CTUT RAG API đang hoạt động (chế độ suy luận CPU, ZeroGPU sẵn sàng)."


if spaces is not None:

    @spaces.GPU
    def zerogpu_status_probe() -> str:
        """Manual ZeroGPU-decorated status probe so startup checks pass without burning quota."""
        return _zerogpu_status_text()

else:

    def zerogpu_status_probe() -> str:
        """Fallback status probe when running locally without the `spaces` package."""
        return "CTUT RAG API đang hoạt động (chế độ suy luận CPU)."


def _default_index_dir(app_dir: Path) -> Path:
    if os.access(app_dir, os.W_OK):
        return app_dir / "data" / "index"
    return Path(tempfile.gettempdir()) / "ctut-rag" / "index"


def apply_default_env(
    environ: MutableMapping[str, str] | None = None,
    *,
    app_dir: Path | None = None,
) -> None:
    """Populate safe runtime defaults without overwriting caller-provided vars or HF_HOME."""
    target = os.environ if environ is None else environ
    resolved_app_dir = Path(app_dir).resolve() if app_dir is not None else _APP_DIR
    defaults = {
        "GRADIO_SSR_MODE": "false",
        "QDRANT_URL": ":memory:",
        "TORCH_THREADS": "2",
        "TRUST_PROXY": "true",
        "TRUSTED_PROXY_HOPS": "1",
        "WARMUP_MODELS_ON_STARTUP": "true",
        "LOG_CONSENT": "false",
        "INDEX_DIR": str(_default_index_dir(resolved_app_dir)),
    }
    for key, value in defaults.items():
        if key == "INDEX_DIR":
            existing = target.get(key)
            if not isinstance(existing, str) or not existing.strip():
                target[key] = value
            else:
                target[key] = existing.strip()
        else:
            target.setdefault(key, value)


def ensure_src_on_path(
    base_dir: Path | None = None,
    *,
    path_list: list[str] | None = None,
) -> Path | None:
    """Prepend `<base_dir>/src` to sys.path only when that directory exists."""
    root = Path(base_dir).resolve() if base_dir is not None else _APP_DIR
    src_dir = root / "src"
    if not src_dir.is_dir():
        return None
    target_path = sys.path if path_list is None else path_list
    src_str = str(src_dir)
    if src_str not in target_path:
        target_path.insert(0, src_str)
    return src_dir


def resolve_server_port(environ: MutableMapping[str, str] | None = None) -> int:
    """Prefer GRADIO_SERVER_PORT over PORT, falling back to 7860 on blank or invalid values."""
    target = os.environ if environ is None else environ
    for key in ("GRADIO_SERVER_PORT", "PORT"):
        raw = target.get(key)
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue
        try:
            port = int(cleaned)
        except ValueError:
            continue
        if 1 <= port <= 65535:
            return port
    return 7860


def report_zerogpu_startup(
    *,
    spaces_module: Any = _UNSET,
    environ: MutableMapping[str, str] | None = None,
) -> bool:
    """Defensively invoke ZeroGPU's startup_report when running on SPACES_ZERO_GPU=true/1."""
    target = os.environ if environ is None else environ
    if target.get("SPACES_ZERO_GPU", "").strip().lower() not in {"true", "1"}:
        return False
    mod = spaces if spaces_module is _UNSET else spaces_module
    zero = getattr(mod, "zero", None)
    client = getattr(zero, "client", None)
    startup_report = getattr(client, "startup_report", None)
    if not callable(startup_report):
        logger.warning("ZeroGPU enabled but spaces.zero.client.startup_report is unavailable.")
        return False
    try:
        startup_report()
    except Exception as exc:
        logger.warning("ZeroGPU startup_report failed: %s", exc)
        return False
    return True


def build_gradio_space_app(
    fastapi_app: Any | None = None,
    *,
    gradio_module: Any | None = None,
    spaces_module: Any = _UNSET,
    environ: MutableMapping[str, str] | None = None,
    app_dir: Path | None = None,
) -> Any:
    """Create a fresh FastAPI instance and mount a minimal Gradio status page at /gradio.

    Note: when ``fastapi_app`` is ``None``, ``create_app()`` reads ``Settings()`` from
    ``os.environ``; pass ``environ`` only for isolated tests (e.g., with an injected
    ``fastapi_app``) to avoid mutating process environment variables.
    """
    ensure_src_on_path(app_dir)
    target_env = os.environ if environ is None else environ
    apply_default_env(target_env, app_dir=app_dir)

    if fastapi_app is None:
        from ctut_rag.api.main import create_app

        feedback_path = Path(target_env["INDEX_DIR"].strip()).parent / "feedback.jsonl"
        app_instance = create_app(feedback_path=feedback_path)
    else:
        app_instance = fastapi_app

    if gradio_module is None:
        import gradio as gr
    else:
        gr = gradio_module

    active_spaces = spaces if spaces_module is _UNSET else spaces_module
    if spaces_module is not _UNSET and active_spaces is not None:
        probe_fn = active_spaces.GPU(_zerogpu_status_text)
    else:
        probe_fn = zerogpu_status_probe

    with gr.Blocks(title="CTUT RAG Chatbot API") as demo:
        gr.Markdown(
            "## CTUT RAG Chatbot API\n"
            "Dịch vụ API hỏi đáp quy chế đào tạo và tính GPA/học bổng tất định "
            "cho sinh viên CTUT.\n\n"
            "- Endpoints: `/`, `/health`, `/chat`, `/chat/stream`, `/tools/gpa`, "
            "`/tools/scholarship`, `/feedback`.\n"
            "- Dữ liệu chỉ mục và góp ý đồng thuận được tách riêng tại Private HF Dataset.\n"
            "- *Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.*"
        )
        status_box = gr.Textbox(
            label="Trạng thái",
            value="Sẵn sàng phục vụ API (suy luận CPU).",
            interactive=False,
        )
        check_btn = gr.Button("Kiểm tra trạng thái")
        check_btn.click(fn=probe_fn, outputs=status_box)

    queue_fn = getattr(demo, "queue", None)
    if callable(queue_fn):
        demo = queue_fn() or demo

    mount_kwargs: dict[str, Any] = {}
    sig = inspect.signature(gr.mount_gradio_app)
    if "ssr_mode" in sig.parameters:
        mount_kwargs["ssr_mode"] = False

    return gr.mount_gradio_app(app_instance, demo, path="/gradio", **mount_kwargs)


def main() -> None:
    """Start Uvicorn serving FastAPI + mounted Gradio status UI on port 7860."""
    space_app = build_gradio_space_app()
    report_zerogpu_startup()
    import uvicorn

    uvicorn.run(space_app, host="0.0.0.0", port=resolve_server_port())


if __name__ == "__main__":
    main()
