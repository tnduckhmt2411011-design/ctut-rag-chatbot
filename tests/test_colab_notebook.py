from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from ctut_rag.config import Settings

NOTEBOOK_PATH = Path(__file__).resolve().parents[1] / "notebooks" / "colab_qwen4_35b_a3b_rag.ipynb"


def _load_notebook() -> dict:
    raw = NOTEBOOK_PATH.read_text(encoding="utf-8")
    return json.loads(raw)


def _cell_source(cell: dict) -> str:
    src = cell.get("source", [])
    return "".join(src) if isinstance(src, list) else str(src)


def _code_source(nb: dict) -> str:
    return "\n".join(
        _cell_source(cell) for cell in nb.get("cells", []) if cell.get("cell_type") == "code"
    )


def test_colab_notebook_schema_syntax_and_clean_outputs() -> None:
    nb = _load_notebook()

    assert nb["nbformat"] == 4
    assert nb["nbformat_minor"] == 5

    cells = nb["cells"]
    assert len(cells) == 12

    for idx, cell in enumerate(cells, start=1):
        cell_type = cell["cell_type"]
        assert cell_type in {"code", "markdown"}
        source = _cell_source(cell)
        first_line = source.splitlines()[0] if source.splitlines() else ""
        assert re.search(rf"\b{idx}\.\s+", first_line), (
            f"Cell {idx} must start with a clearly numbered heading '{idx}. '"
        )

        if cell_type == "code":
            assert cell["outputs"] == []
            assert cell["execution_count"] is None
            python_lines = [
                line for line in source.splitlines() if not line.lstrip().startswith("!")
            ]
            ast.parse("\n".join(python_lines))


def test_colab_notebook_security_and_rag_flags_enforced() -> None:
    nb = _load_notebook()
    code_src = _code_source(nb)

    required_substrings = [
        # GitHub API 403 guard + CUDA verification & cmake fallback
        "resp.status_code == 200",
        "isinstance(releases, list)",
        r"CUDA\d+\s*:",
        "--list-devices",
        "cmake",
        "-DGGML_CUDA=ON",
        # Model, quant, alias, Drive cache & atomic copy, disk check
        "unsloth/Qwen4-35B-A3B-GGUF",
        'QUANT = "UD-IQ4_XS"',
        'MODEL_ALIAS = f"qwen4-35b-a3b-{QUANT.lower()}"',
        "USE_DRIVE_CACHE = False",
        ".tmp",
        "os.replace",
        ">= 35",
        # API key via env var (never CLI argv)
        "LLAMA_API_KEY",
        "len(API_KEY) < 16",
        'env["LLAMA_API_KEY"] = API_KEY',
        "secrets.token_urlsafe(24)",
        # Exact process termination
        "pkill",
        '"-x"',
        '"llama-server"',
        '"cloudflared"',
        # Required llama-server flags & defaults for Colab Pro L4 RAG
        "--model",
        "--alias",
        "--host",
        '"127.0.0.1"',
        "--port",
        '"11434"',
        "--ctx-size",
        "CTX_SIZE = 16384",
        "--parallel",
        "PARALLEL_SLOTS = 1",
        "-ngl",
        "N_GPU_LAYERS = 99",
        "--flash-attn",
        '"on"',
        "--cache-type-k",
        'KV_CACHE_TYPE = "q8_0"',
        "--cache-type-v",
        "--fit",
        '"off"',
        "--load-mode",
        '"mmap"',
        "--lazy-mode",
        '"on"',
        "-ot",
        "per_layer_token_embd=CPU",
        "--no-webui",
        "--jinja",
        "-n",
        "2048",
        "--reasoning",
        '"off"',
        "--temp",
        "0.2",
        "--top-p",
        "0.8",
        "--top-k",
        "20",
        "--min-p",
        "0.0",
        "--presence-penalty",
        "1.5",
        # Internal smoke & tunnel security checks
        "Authorization",
        "/props",
        "compute_gpa",
        "/v1/chat/completions",
        "401",
        "404",
        "200",
    ]

    for needle in required_substrings:
        assert needle in code_src, f"Missing required code-cell fragment: {needle!r}"

    # Verify explicit status checks in Cell 9 for root, unauth /props, unauth chat, and auth chat
    cell9_src = _cell_source(nb["cells"][8])
    assert re.search(r"401.*404|404.*401", cell9_src)
    assert re.search(r"/props.*401", cell9_src, re.DOTALL)
    assert re.search(r"/v1/chat/completions.*401", cell9_src, re.DOTALL)
    assert re.search(
        r"/v1/chat/completions.*Authorization.*Bearer.*API_KEY.*==\s*200",
        cell9_src,
        re.DOTALL,
    )

    # Check forbidden substrings ONLY on code cells (markdown may warn against --api-key)
    forbidden_code_substrings = [
        "--api-key",
        'pkill", "-9", "-f"',
        "pkill -9 -f",
        "Bearer local",
        "AIza",
        "print(API_KEY",
        'print("API_KEY:", API_KEY',
        'print(f"{API_KEY',
        "print(f'{API_KEY",
    ]
    for forbidden in forbidden_code_substrings:
        assert forbidden not in code_src, f"Forbidden fragment found in code cells: {forbidden!r}"

    # Ensure markdown cells do not leak hardcoded secrets either
    md_src = "\n".join(
        _cell_source(cell) for cell in nb.get("cells", []) if cell.get("cell_type") == "markdown"
    )
    assert "AIza" not in md_src
    assert "Bearer local" not in md_src

    # Verify default MODEL_ALIAS aligns with Settings.openai_compat_model
    expected_alias = f"qwen4-35b-a3b-{'UD-IQ4_XS'.lower()}"
    assert expected_alias == Settings(_env_file=None).openai_compat_model
