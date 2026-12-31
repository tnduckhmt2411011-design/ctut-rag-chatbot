"""CLI for syncing CTUT RAG index/feedback with a Private Hugging Face Dataset
and staging a clean Docker or Gradio directory for Hugging Face Spaces.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ctut_rag.deploy.hf_storage import (
    ALLOWLISTED_INDEX_FILES,
    ensure_private_dataset,
    sanitize_hf_error,
    snapshot_sqlite_db,
    validate_hf_prefix,
    validate_repo_id,
)
from ctut_rag.retrieval.index_io import atomic_write_text

_DOCKER_SPACE_ALLOWLIST_FILES: tuple[tuple[str, str], ...] = (
    ("Dockerfile", "Dockerfile"),
    ("deploy/hf_space/README.md", "README.md"),
    ("pyproject.toml", "pyproject.toml"),
    ("uv.lock", "uv.lock"),
    (".dockerignore", ".dockerignore"),
)
_GRADIO_SPACE_ALLOWLIST_FILES: tuple[tuple[str, str], ...] = (
    ("deploy/hf_space_gradio/README.md", "README.md"),
    ("deploy/hf_space_gradio/app.py", "app.py"),
    ("deploy/hf_space_gradio/requirements.txt", "requirements.txt"),
)
_VALID_SPACE_SDKS = frozenset({"docker", "gradio"})
_SPACE_ALLOWLIST_DIRS: tuple[str, ...] = ("src", "rules")
_SECRET_PATTERNS: tuple[re.Pattern[bytes], ...] = (
    re.compile(rb"AIza[0-9A-Za-z_-]{16,}"),
    re.compile(rb"(?<![A-Za-z0-9_])hf_[0-9A-Za-z]{12,}(?![A-Za-z0-9_])"),
)
_FORBIDDEN_NAMES = frozenset({".env", "HANDOFF.md"})


def _require_hf_token(explicit: str | None = None) -> str:
    raw = explicit if explicit is not None else os.environ.get("HF_TOKEN", "")
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Thiếu biến môi trường HF_TOKEN.")
    return cleaned


def push_index(
    *,
    repo_id: str,
    index_dir: Path,
    prefix: str = "index",
    token: str,
    allow_public: bool = False,
    api: Any | None = None,
) -> int:
    """Snapshot SQLite WAL cache and upload all 4 index files in one atomic HF commit."""
    safe_repo = validate_repo_id(repo_id)
    safe_prefix = validate_hf_prefix(prefix)
    cleaned_token = _require_hf_token(token)

    from huggingface_hub import CommitOperationAdd, HfApi

    client = api if api is not None else HfApi(token=cleaned_token)
    if not allow_public:
        ensure_private_dataset(safe_repo, token=cleaned_token, api=client)

    with tempfile.TemporaryDirectory(prefix="ctut_push_index_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        operations: list[Any] = []
        for rel in ALLOWLISTED_INDEX_FILES:
            src_path = index_dir / rel
            if not src_path.is_file():
                raise FileNotFoundError(f"Thiếu tệp chỉ mục bắt buộc: {src_path}")
            upload_path = src_path
            if rel == "embed_cache/embeddings.sqlite3":
                snap_path = tmp_root / "embeddings.sqlite3"
                snapshot_sqlite_db(src_path, snap_path)
                upload_path = snap_path
            operations.append(
                CommitOperationAdd(
                    path_in_repo=f"{safe_prefix}/{rel}",
                    path_or_fileobj=str(upload_path),
                )
            )

        try:
            client.create_commit(
                repo_id=safe_repo,
                repo_type="dataset",
                operations=operations,
                commit_message=f"Update CTUT index ({len(operations)} files)",
                token=cleaned_token,
            )
        except Exception as exc:
            detail = sanitize_hf_error(exc, token=cleaned_token)
            raise RuntimeError(f"Lỗi push-index lên Hugging Face: {detail}") from None

    return len(operations)


def pull_feedback(
    *,
    repo_id: str,
    out_path: Path,
    prefix: str = "feedback",
    token: str,
    api: Any | None = None,
    download_fn: Callable[..., str] | None = None,
) -> int:
    """Download, merge, and deduplicate feedback JSONL batches from the HF dataset."""
    safe_repo = validate_repo_id(repo_id)
    safe_prefix = validate_hf_prefix(prefix)
    cleaned_token = _require_hf_token(token)

    from huggingface_hub import HfApi, hf_hub_download

    client = api if api is not None else HfApi(token=cleaned_token)
    downloader = download_fn if download_fn is not None else hf_hub_download

    try:
        files = client.list_repo_files(
            repo_id=safe_repo,
            repo_type="dataset",
            token=cleaned_token,
        )
    except Exception as exc:
        detail = sanitize_hf_error(exc, token=cleaned_token)
        raise RuntimeError(f"Lỗi liệt kê feedback trên Hugging Face: {detail}") from None

    target_files = sorted(
        f for f in files if f.startswith(f"{safe_prefix}/") and f.endswith(".jsonl")
    )
    seen: set[tuple[str, str, str, str | None]] = set()
    rows: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="ctut_pull_fb_") as tmp_dir:
        for remote_file in target_files:
            try:
                local = downloader(
                    repo_id=safe_repo,
                    repo_type="dataset",
                    filename=remote_file,
                    token=cleaned_token,
                    cache_dir=tmp_dir,
                )
            except Exception as exc:
                detail = sanitize_hf_error(exc, token=cleaned_token)
                raise RuntimeError(f"Lỗi tải feedback batch: {detail}") from None
            for raw_line in Path(local).read_text(encoding="utf-8").splitlines():
                stripped = raw_line.strip()
                if not stripped:
                    continue
                obj = json.loads(stripped)
                key = (
                    str(obj.get("timestamp_utc", "")),
                    str(obj.get("message_id", "")),
                    str(obj.get("rating", "")),
                    None if obj.get("comment") is None else str(obj.get("comment")),
                )
                if key in seen:
                    continue
                seen.add(key)
                rows.append(obj)

    rows.sort(key=lambda r: (str(r.get("timestamp_utc", "")), str(r.get("message_id", ""))))
    content = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    if content:
        content += "\n"
    atomic_write_text(out_path, content)
    return len(rows)


def _scan_staged_dir(out_dir: Path) -> None:
    for item in out_dir.rglob("*"):
        if item.is_symlink():
            raise RuntimeError(f"Không cho phép symlink trong thư mục Space: {item}")
        name = item.name
        if name in _FORBIDDEN_NAMES or name.startswith(".env."):
            raise RuntimeError(f"Phát hiện tệp cấm trong thư mục Space: {name}")
        if not item.is_file():
            continue
        raw = item.read_bytes()
        for pat in _SECRET_PATTERNS:
            if pat.search(raw):
                raise RuntimeError(f"Phát hiện chuỗi nghi là bí mật trong {item.name}.")


def prepare_space(
    *,
    repo_root: Path,
    out_dir: Path,
    force: bool = False,
    sdk: str = "docker",
) -> Path:
    """Stage a clean, allowlisted HF Spaces directory (docker or gradio) with secret scanning."""
    if sdk not in _VALID_SPACE_SDKS:
        raise ValueError(f"sdk không hợp lệ: {sdk!r}. Chỉ hỗ trợ 'docker' hoặc 'gradio'.")
    allowlist_files = (
        _DOCKER_SPACE_ALLOWLIST_FILES if sdk == "docker" else _GRADIO_SPACE_ALLOWLIST_FILES
    )
    resolved_root = repo_root.resolve()
    resolved_out = out_dir.resolve()
    if (
        resolved_out == resolved_root
        or resolved_root in resolved_out.parents
        or resolved_out in resolved_root.parents
        or resolved_out == resolved_out.parent
    ):
        raise ValueError("out_dir không được nằm bên trong, chứa repo, hoặc là thư mục gốc.")

    if resolved_out.exists() and any(resolved_out.iterdir()) and not force:
        raise ValueError("out_dir đã có dữ liệu; truyền --force để ghi đè.")

    with tempfile.TemporaryDirectory(prefix="ctut_space_stage_") as tmp_dir:
        stage_root = Path(tmp_dir) / "stage"
        stage_root.mkdir(parents=True, exist_ok=True)

        for src_rel, dst_rel in allowlist_files:
            src_file = resolved_root / src_rel
            if src_file.is_symlink():
                raise RuntimeError(f"Không cho phép symlink: {src_file}")
            if not src_file.is_file():
                raise FileNotFoundError(f"Thiếu tệp bắt buộc cho HF Space: {src_file}")
            dst_file = stage_root / dst_rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)

        for dir_rel in _SPACE_ALLOWLIST_DIRS:
            src_dir = resolved_root / dir_rel
            if src_dir.is_symlink():
                raise RuntimeError(f"Không cho phép symlink: {src_dir}")
            if not src_dir.is_dir():
                raise FileNotFoundError(f"Thiếu thư mục bắt buộc cho HF Space: {src_dir}")
            dst_dir = stage_root / dir_rel
            for src_item in src_dir.rglob("*"):
                rel = src_item.relative_to(src_dir)
                if "__pycache__" in rel.parts or src_item.suffix in {".pyc", ".pyo"}:
                    continue
                if src_item.is_symlink():
                    raise RuntimeError(f"Không cho phép symlink: {src_item}")
                dst_item = dst_dir / rel
                if src_item.is_dir():
                    dst_item.mkdir(parents=True, exist_ok=True)
                else:
                    dst_item.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_item, dst_item)

        _scan_staged_dir(stage_root)

        if resolved_out.exists():
            shutil.rmtree(resolved_out)
        shutil.copytree(stage_root, resolved_out)

    return resolved_out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="HF Dataset & Space helper for CTUT Closed Beta")
    sub = parser.add_subparsers(dest="command", required=True)

    p_push = sub.add_parser("push-index", help="Upload 4 index files atomically to HF dataset")
    p_push.add_argument("--repo", required=True)
    p_push.add_argument("--index-dir", type=Path, default=Path("data/index"))
    p_push.add_argument("--prefix", default="index")
    p_push.add_argument("--allow-public", action="store_true")

    p_pull = sub.add_parser("pull-feedback", help="Download and deduplicate feedback JSONL")
    p_pull.add_argument("--repo", required=True)
    p_pull.add_argument("--out", type=Path, required=True)
    p_pull.add_argument("--prefix", default="feedback")

    p_prep = sub.add_parser("prepare-space", help="Stage clean directory for HF Spaces")
    p_prep.add_argument("--out-dir", type=Path, required=True)
    p_prep.add_argument("--sdk", choices=("docker", "gradio"), default="docker")
    p_prep.add_argument("--force", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "push-index":
        count = push_index(
            repo_id=args.repo,
            index_dir=args.index_dir,
            prefix=args.prefix,
            token=_require_hf_token(),
            allow_public=args.allow_public,
        )
        print(f"PUSH_INDEX_OK files={count}")
        return 0
    if args.command == "pull-feedback":
        total = pull_feedback(
            repo_id=args.repo,
            out_path=args.out,
            prefix=args.prefix,
            token=_require_hf_token(),
        )
        print(f"PULL_FEEDBACK_OK rows={total}")
        return 0
    if args.command == "prepare-space":
        out = prepare_space(
            repo_root=Path.cwd(),
            out_dir=args.out_dir,
            force=args.force,
            sdk=args.sdk,
        )
        print(f"PREPARE_SPACE_OK dir={out}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
