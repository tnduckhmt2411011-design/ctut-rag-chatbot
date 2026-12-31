import re
from pathlib import Path

import yaml


def test_dockerfiles_and_compose_meet_task16_requirements() -> None:
    dockerfile = Path("Dockerfile")
    web_dockerfile = Path("web/Dockerfile")
    dockerignore = Path(".dockerignore")
    web_dockerignore = Path("web/.dockerignore")
    compose_path = Path("docker-compose.yml")

    for req_file in (dockerfile, web_dockerfile, dockerignore, web_dockerignore, compose_path):
        assert req_file.is_file(), f"Thiếu file đóng gói: {req_file}"

    api_df_text = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in api_df_text
    assert re.search(r'--workers(?:"\s*,\s*"|\s+)1', api_df_text)
    assert "HF_HOME" in api_df_text
    assert "PORT=" in api_df_text
    assert "ARG PRELOAD_HF_MODELS=0" in api_df_text
    assert "USER appuser" in api_df_text
    assert "chown -R appuser:appuser /app/data /home/appuser" in api_df_text
    assert "HEALTHCHECK" in api_df_text

    hf_readme = Path("deploy/hf_space/README.md")
    assert hf_readme.is_file(), "Thiếu deploy/hf_space/README.md"
    hf_text = hf_readme.read_text(encoding="utf-8")
    assert "sdk: docker" in hf_text
    assert "app_port: 8000" in hf_text

    dockerignore_text = dockerignore.read_text(encoding="utf-8")
    assert "**/__pycache__" in dockerignore_text
    assert "**/*.py[cod]" in dockerignore_text

    web_df_text = web_dockerfile.read_text(encoding="utf-8")
    assert "FROM node:24-alpine" in web_df_text
    assert "server.js" in web_df_text
    assert "USER nextjs" in web_df_text

    compose_raw = compose_path.read_text(encoding="utf-8")
    assert "AIza" not in compose_raw
    compose = yaml.safe_load(compose_raw)
    services = compose["services"]
    assert {"qdrant", "api", "web"} <= set(services.keys())
    assert services["qdrant"]["image"] == "qdrant/qdrant:v1.20.2"
    qdrant_hc = " ".join(services["qdrant"]["healthcheck"]["test"])
    assert "^HTTP/1\\.[01] 200" in qdrant_hc
    assert "./data/index:/app/data/index" in services["api"]["volumes"]
    assert "hf_cache:/home/appuser/.cache" in services["api"]["volumes"]
    assert "hf_cache" in compose["volumes"]
    assert services["web"]["depends_on"]["api"]["condition"] == "service_healthy"
    assert {
        "GEMINI_TEMPERATURE",
        "RATE_LIMIT_RPM",
        "DAILY_CHAT_LIMIT",
        "TRUSTED_PROXY_HOPS",
        "OPENAI_COMPAT_URL",
        "OPENAI_COMPAT_API_KEY",
        "OPENAI_COMPAT_MODEL",
        "OPENAI_COMPAT_TEMPERATURE",
        "OPENAI_COMPAT_MAX_TOKENS",
        "OPENAI_COMPAT_TIMEOUT",
    } <= set(services["api"]["environment"].keys())


def test_ci_workflow_is_valid_yaml_and_runs_required_offline_checks() -> None:
    ci_path = Path(".github/workflows/ci.yml")
    assert ci_path.is_file(), "Thiếu .github/workflows/ci.yml"

    raw = ci_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    # PyYAML 1.1 parses bare `on:` as boolean True if unquoted, or str "on".
    triggers = data.get("on") or data.get(True)
    assert triggers is not None
    jobs = data["jobs"]
    assert {"backend-ci", "frontend-ci", "docker-validate"} <= set(jobs.keys())

    backend_steps = " ".join(
        " ".join(str(step.get("run", "")).replace("\\\n", " ").split())
        for step in jobs["backend-ci"]["steps"]
    )
    assert "ruff check ." in backend_steps
    assert "pytest -q" in backend_steps
    assert "ci_eval_smoke.py" in backend_steps
    assert "eval.run_eval --stage score" in backend_steps
    assert "nvidia-|triton|cuda-" in backend_steps
    assert "validate_manifest.py" not in backend_steps

    frontend_steps = "\n".join(str(step.get("run", "")) for step in jobs["frontend-ci"]["steps"])
    assert "npm run typecheck" in frontend_steps
    assert "node --test" in frontend_steps
    assert "npm run build" in frontend_steps
    assert frontend_steps.index("npm run build") < frontend_steps.index("npm run typecheck")

    docker_steps = "\n".join(str(step.get("run", "")) for step in jobs["docker-validate"]["steps"])
    assert "docker compose config -q" in docker_steps
    assert "docker build -t ctut-rag-api:ci ." in docker_steps
    assert "docker build -t ctut-rag-web:ci ./web" in docker_steps


def test_gradio_zerogpu_space_config_matches_hf_requirements() -> None:
    base = Path("deploy/hf_space_gradio")
    readme = base / "README.md"
    app_py = base / "app.py"
    req_txt = base / "requirements.txt"

    for path in (readme, app_py, req_txt):
        assert path.is_file(), f"Thiếu file Gradio Space: {path}"

    raw_readme = readme.read_text(encoding="utf-8")
    parts = raw_readme.split("---", 2)
    assert len(parts) >= 3
    meta = yaml.safe_load(parts[1])
    assert meta["sdk"] == "gradio"
    assert meta["sdk_version"] == "6.34.0"
    assert isinstance(meta["python_version"], str) and meta["python_version"] == "3.12"
    assert meta["app_file"] == "app.py"
    assert meta["pinned"] is False
    assert "app_port" not in meta

    req_lines = [
        line.strip()
        for line in req_txt.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    pkg_names: dict[str, str] = {}
    for line in req_lines:
        name = re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0].strip().lower()
        pkg_names[name] = line

    for forbidden in ("torch", "torchvision", "torchaudio", "gradio", "spaces"):
        assert forbidden not in pkg_names, f"Không được ghim gói xung đột ZeroGPU: {forbidden}"

    for required in (
        "fastapi",
        "httpx",
        "huggingface-hub",
        "pydantic",
        "pydantic-settings",
        "pyyaml",
        "qdrant-client",
        "rank-bm25",
        "sentence-transformers",
        "underthesea",
        "uvicorn",
    ):
        assert required in pkg_names, f"Thiếu gói runtime: {required}"
    assert "underthesea>=9.0" in pkg_names["underthesea"]

    app_text = app_py.read_text(encoding="utf-8")
    assert "import spaces" in app_text
    assert "@spaces.GPU" in app_text
