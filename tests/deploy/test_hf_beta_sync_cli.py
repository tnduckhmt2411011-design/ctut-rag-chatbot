import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts import hf_beta_sync


def _seed_index_dir(idx_dir: Path) -> None:
    (idx_dir / "embed_cache").mkdir(parents=True)
    chunks = idx_dir / "chunks.jsonl"
    chunks.write_text('{"id":"c1"}\n', encoding="utf-8")
    (idx_dir / "index_meta.json").write_text('{"dim":2}', encoding="utf-8")
    (idx_dir / "bm25_tokens.json").write_text("[]", encoding="utf-8")
    db = idx_dir / "embed_cache" / "embeddings.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE embeddings (key TEXT PRIMARY KEY, dim INTEGER, vec BLOB)")
        conn.execute("INSERT INTO embeddings VALUES ('k1', 2, ?)", (b"\x00" * 8,))
        conn.commit()


def test_push_index_uses_single_atomic_commit_and_enforces_private(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idx_dir = tmp_path / "index"
    _seed_index_dir(idx_dir)
    commits: list[dict[str, Any]] = []

    class _FakeHfApi:
        def __init__(self, *, private: bool = True) -> None:
            self._private = private

        def dataset_info(self, repo_id: str, token: str | None = None) -> Any:
            del repo_id, token
            return SimpleNamespace(private=self._private)

        def create_commit(self, **kwargs: Any) -> None:
            commits.append(kwargs)

    monkeypatch.setenv("HF_TOKEN", "hf_cli_secret")
    with pytest.raises(RuntimeError, match="private"):
        hf_beta_sync.push_index(
            repo_id="owner/ds",
            index_dir=idx_dir,
            token="hf_cli_secret",
            api=_FakeHfApi(private=False),
        )
    assert commits == []

    count = hf_beta_sync.push_index(
        repo_id="owner/ds",
        index_dir=idx_dir,
        token="hf_cli_secret",
        api=_FakeHfApi(private=True),
    )
    assert count == 4
    assert len(commits) == 1
    assert len(commits[0]["operations"]) == 4
    assert commits[0]["repo_type"] == "dataset"


def test_pull_feedback_merges_and_deduplicates(tmp_path: Path) -> None:
    b1 = tmp_path / "b1.jsonl"
    b2 = tmp_path / "b2.jsonl"
    row_a = json.dumps(
        {
            "timestamp_utc": "2026-12-25T07:00:00+00:00",
            "message_id": "m1",
            "rating": "up",
            "comment": "good",
        }
    )
    row_b = json.dumps(
        {
            "timestamp_utc": "2026-12-25T07:01:00+00:00",
            "message_id": "m2",
            "rating": "down",
            "comment": None,
        }
    )
    b1.write_text(f"{row_a}\n", encoding="utf-8")
    b2.write_text(f"{row_a}\n{row_b}\n", encoding="utf-8")

    class _ListApi:
        def list_repo_files(self, repo_id: str, repo_type: str, token: str) -> list[str]:
            del repo_id, repo_type, token
            return [
                "index/chunks.jsonl",
                "feedback/2026-12-25/b1.jsonl",
                "feedback/2026-12-25/b2.jsonl",
            ]

    def _download(**kwargs: Any) -> str:
        return str(b1 if kwargs["filename"].endswith("b1.jsonl") else b2)

    out_path = tmp_path / "merged.jsonl"
    total = hf_beta_sync.pull_feedback(
        repo_id="owner/ds",
        out_path=out_path,
        token="hf_pull",
        api=_ListApi(),
        download_fn=_download,
    )
    assert total == 2
    rows = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert [r["message_id"] for r in rows] == ["m1", "m2"]


def test_prepare_space_allowlist_skips_pycache_guards_overwrite_and_secrets(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / "src" / "pkg" / "__pycache__").mkdir(parents=True)
    (repo / "rules").mkdir(parents=True)
    (repo / "deploy" / "hf_space").mkdir(parents=True)
    (repo / "data").mkdir(parents=True)
    (repo / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (repo / ".dockerignore").write_text(".env\n", encoding="utf-8")
    (repo / "deploy" / "hf_space" / "README.md").write_text(
        "---\nsdk: docker\n---\n", encoding="utf-8"
    )
    (repo / "src" / "pkg" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "src" / "pkg" / "__pycache__" / "mod.pyc").write_bytes(b"pyc")
    (repo / "rules" / "grading.yaml").write_text("verified: true\n", encoding="utf-8")
    (repo / ".env").write_text("GEMINI_API_KEY=AIza1234567890\n", encoding="utf-8")
    (repo / "HANDOFF.md").write_text("secret\n", encoding="utf-8")
    (repo / "data" / "manifest.csv").write_text("doc_id\n", encoding="utf-8")

    out_dir = tmp_path / "space_out"
    hf_beta_sync.prepare_space(repo_root=repo, out_dir=out_dir)
    assert (out_dir / "README.md").is_file()
    assert (out_dir / "Dockerfile").is_file()
    assert (out_dir / "src" / "pkg" / "mod.py").is_file()
    assert not (out_dir / "src" / "pkg" / "__pycache__").exists()
    assert not (out_dir / ".env").exists()
    assert not (out_dir / "HANDOFF.md").exists()
    assert not (out_dir / "data").exists()

    # Non-empty dir refused without --force.
    with pytest.raises(ValueError, match="--force"):
        hf_beta_sync.prepare_space(repo_root=repo, out_dir=out_dir)

    # Writing inside repo root, ancestor dir, or root refused (keeping repo intact).
    with pytest.raises(ValueError, match="repo"):
        hf_beta_sync.prepare_space(repo_root=repo, out_dir=repo / "staging")
    with pytest.raises(ValueError, match="repo"):
        hf_beta_sync.prepare_space(repo_root=repo, out_dir=repo.parent, force=True)
    assert (repo / "Dockerfile").is_file()

    # Secret inside staged source aborts and leaves zero leaked files in out_dir.
    clean_out = tmp_path / "clean_target"
    leak_py = repo / "src" / "pkg" / "leak.py"
    leak_py.write_text('TOKEN = "hf_LeakAbc12345"\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="secret|bí mật"):
        hf_beta_sync.prepare_space(repo_root=repo, out_dir=clean_out, force=True)
    assert not clean_out.exists()
    leak_py.unlink()

    # Non-UTF-8 binary file carrying embedded secret is also caught and cleaned up.
    blob = repo / "src" / "pkg" / "blob.bin"
    blob.write_bytes(b"\xff\xfe" + b"hf_BinarySecret123456")
    with pytest.raises(RuntimeError, match="secret|bí mật"):
        hf_beta_sync.prepare_space(repo_root=repo, out_dir=clean_out, force=True)
    assert not clean_out.exists()
    blob.unlink()

    # Top-level symlinked src/ dir is rejected when supported by OS.
    symlink_repo = tmp_path / "sym_repo"
    symlink_repo.mkdir()
    for name in ("Dockerfile", "pyproject.toml", "uv.lock", ".dockerignore"):
        (symlink_repo / name).write_bytes((repo / name).read_bytes())
    (symlink_repo / "deploy" / "hf_space").mkdir(parents=True)
    (symlink_repo / "deploy" / "hf_space" / "README.md").write_text(
        "---\nsdk: docker\n---\n", encoding="utf-8"
    )
    (symlink_repo / "rules").mkdir()
    try:
        (symlink_repo / "src").symlink_to(repo / "src", target_is_directory=True)
    except OSError:
        pass
    else:
        with pytest.raises(RuntimeError, match="symlink"):
            hf_beta_sync.prepare_space(repo_root=symlink_repo, out_dir=tmp_path / "sym_out")


def test_prepare_space_succeeds_on_real_repo(tmp_path: Path) -> None:
    out_dir = tmp_path / "real_space"
    staged = hf_beta_sync.prepare_space(repo_root=Path.cwd(), out_dir=out_dir)
    assert (staged / "Dockerfile").is_file()
    assert (staged / "README.md").is_file()
    assert (staged / "pyproject.toml").is_file()
    assert (staged / "uv.lock").is_file()
    assert (staged / "src" / "ctut_rag" / "api" / "main.py").is_file()
    assert (staged / "rules" / "grading.yaml").is_file()
    for forbidden in (".env", "HANDOFF.md", "data", "eval", "tests", ".git"):
        assert not (staged / forbidden).exists()


def test_prepare_space_gradio_sdk_and_cli_validation(tmp_path: Path) -> None:
    out_dir = tmp_path / "real_gradio_space"
    staged = hf_beta_sync.prepare_space(repo_root=Path.cwd(), out_dir=out_dir, sdk="gradio")
    assert (staged / "README.md").is_file()
    assert "sdk: gradio" in (staged / "README.md").read_text(encoding="utf-8")
    assert (staged / "app.py").is_file()
    assert (staged / "requirements.txt").is_file()
    assert (staged / "src" / "ctut_rag" / "api" / "main.py").is_file()
    assert (staged / "rules" / "grading.yaml").is_file()
    for excluded in (
        "Dockerfile",
        "pyproject.toml",
        "uv.lock",
        ".dockerignore",
        ".env",
        "HANDOFF.md",
        "data",
        "eval",
        "tests",
        ".git",
    ):
        assert not (staged / excluded).exists()

    with pytest.raises(ValueError, match="sdk"):
        hf_beta_sync.prepare_space(repo_root=Path.cwd(), out_dir=tmp_path / "bad_sdk", sdk="static")

    parser = hf_beta_sync.build_parser()
    assert parser.parse_args(["prepare-space", "--out-dir", str(out_dir)]).sdk == "docker"
    assert (
        parser.parse_args(["prepare-space", "--out-dir", str(out_dir), "--sdk", "gradio"]).sdk
        == "gradio"
    )
    with pytest.raises(SystemExit):
        parser.parse_args(["prepare-space", "--out-dir", str(out_dir), "--sdk", "static"])
