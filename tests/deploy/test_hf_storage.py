import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ctut_rag.api.main import create_app
from ctut_rag.config import Settings
from ctut_rag.deploy.hf_storage import (
    ALLOWLISTED_INDEX_FILES,
    FeedbackBatchSyncer,
    bootstrap_index_from_hf,
    ensure_private_dataset,
    sanitize_hf_error,
    snapshot_sqlite_db,
)
from ctut_rag.generation.pipeline import RagPipeline
from ctut_rag.ingest.models import Chunk
from ctut_rag.llm.base import LLMResponse, Message, ToolSpec
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.index_io import compute_file_sha256
from ctut_rag.retrieval.reranker import CrossEncoderReranker
from ctut_rag.retrieval.store import RetrievedChunk


class _FakeApi:
    def __init__(self, *, private: bool = True, fail_upload: bool = False) -> None:
        self.private = private
        self.fail_upload = fail_upload
        self.uploads: list[tuple[str, bytes]] = []
        self.upload_started = threading.Event()
        self.allow_upload_finish = threading.Event()
        self.allow_upload_finish.set()

    def dataset_info(self, repo_id: str, token: str | None = None) -> Any:
        del repo_id, token
        return SimpleNamespace(private=self.private)

    def upload_file(
        self,
        *,
        path_or_fileobj: Any,
        path_in_repo: str,
        repo_id: str,
        repo_type: str,
        token: str,
        commit_message: str,
    ) -> None:
        del repo_id, repo_type, commit_message
        self.upload_started.set()
        self.allow_upload_finish.wait(timeout=5.0)
        if self.fail_upload:
            raise RuntimeError(f"HF hub error with Authorization: Bearer {token}")
        data = path_or_fileobj.read()
        self.uploads.append((path_in_repo, data))


def test_sanitize_hf_error_strips_explicit_and_pattern_tokens() -> None:
    msg = sanitize_hf_error(
        RuntimeError(
            "fail hf_AbCdEf123456 on hf_feedback_prefix and Bearer custom-tok-999"
        ),
        token="custom-tok-999",
    )
    assert "hf_AbCdEf123456" not in msg
    assert "custom-tok-999" not in msg
    assert "hf_feedback_prefix" in msg
    assert "[REDACTED]" in msg

    # Token straddling char-300 truncation boundary must not leak its prefix.
    straddle = ("a" * 294) + "hf_BoundaryToken999999"
    redacted_straddle = sanitize_hf_error(RuntimeError(straddle))
    assert "hf_Bound" not in redacted_straddle
    assert "BoundaryToken" not in redacted_straddle


def test_ensure_private_dataset_rejects_public_and_sanitizes_errors() -> None:
    ensure_private_dataset("owner/ds", token="hf_secret123", api=_FakeApi(private=True))
    with pytest.raises(RuntimeError, match="private"):
        ensure_private_dataset("owner/ds", token="hf_secret123", api=_FakeApi(private=False))

    class _ErrApi:
        def dataset_info(self, repo_id: str, token: str | None = None) -> Any:
            del repo_id
            raise ConnectionError(f"bad token {token}")

    with pytest.raises(RuntimeError) as exc_info:
        ensure_private_dataset("owner/ds", token="hf_supersecret99", api=_ErrApi())
    assert "hf_supersecret99" not in str(exc_info.value)


def test_snapshot_sqlite_db_captures_uncheckpointed_wal_rows(tmp_path: Path) -> None:
    src = tmp_path / "src" / "embeddings.sqlite3"
    src.parent.mkdir(parents=True)
    # Keep a WAL writer connection open without checkpointing so rows live in -wal.
    writer = sqlite3.connect(src)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE embeddings (key TEXT PRIMARY KEY, dim INTEGER, vec BLOB)")
    writer.executemany(
        "INSERT INTO embeddings (key, dim, vec) VALUES (?, ?, ?)",
        [(f"k{i}", 2, b"\x00" * 8) for i in range(5)],
    )
    writer.commit()
    try:
        dst = tmp_path / "snapshot.sqlite3"
        count = snapshot_sqlite_db(src, dst)
        assert count == 5
        assert dst.is_file()
        assert not Path(f"{dst}-wal").exists()
        with sqlite3.connect(dst) as check_conn:
            assert check_conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert check_conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0] == 5
    finally:
        writer.close()

    # Empty embeddings table must raise RuntimeError (not WinError 32) and remove dst_path.
    empty_src = tmp_path / "empty_src.sqlite3"
    empty_conn = sqlite3.connect(empty_src)
    empty_conn.execute("CREATE TABLE embeddings (key TEXT PRIMARY KEY, dim INTEGER, vec BLOB)")
    empty_conn.commit()
    empty_conn.close()
    empty_dst = tmp_path / "empty_dst.sqlite3"
    with pytest.raises(RuntimeError, match="rỗng"):
        snapshot_sqlite_db(empty_src, empty_dst)
    assert not empty_dst.exists()


def test_bootstrap_index_from_hf_missing_any_sha256_wal_cleanup_and_order(tmp_path: Path) -> None:
    src_dir = tmp_path / "remote"
    src_dir.mkdir()
    (src_dir / "embed_cache").mkdir()
    chunks_bytes = b'{"id":"c1"}\n'
    (src_dir / "chunks.jsonl").write_bytes(chunks_bytes)
    chunks_sha = compute_file_sha256(src_dir / "chunks.jsonl")
    (src_dir / "index_meta.json").write_text(
        json.dumps({"chunks_sha256": chunks_sha}), encoding="utf-8"
    )
    (src_dir / "bm25_tokens.json").write_text("[]", encoding="utf-8")
    (src_dir / "embed_cache" / "embeddings.sqlite3").write_bytes(b"sqlite-data")

    download_calls: list[str] = []

    def _fake_download(**kwargs: Any) -> str:
        fname = str(kwargs["filename"])
        download_calls.append(fname)
        rel = fname.removeprefix("index/")
        return str(src_dir / rel)

    # Seed partial index (missing bm25_tokens.json) + stale -wal/-shm files.
    idx_dir = tmp_path / "idx"
    (idx_dir / "embed_cache").mkdir(parents=True)
    (idx_dir / "chunks.jsonl").write_bytes(b"old-chunks")
    (idx_dir / "embed_cache" / "embeddings.sqlite3-wal").write_bytes(b"stale-wal")
    (idx_dir / "embed_cache" / "embeddings.sqlite3-shm").write_bytes(b"stale-shm")
    (idx_dir / "embed_cache" / "embeddings.sqlite3-journal").write_bytes(b"stale-journal")

    downloaded = bootstrap_index_from_hf(
        idx_dir,
        repo_id="owner/ds",
        token="hf_tok123",
        api=_FakeApi(private=True),
        download_fn=_fake_download,
    )
    assert downloaded is True
    assert ALLOWLISTED_INDEX_FILES[-1] == "chunks.jsonl"
    assert not (idx_dir / "embed_cache" / "embeddings.sqlite3-wal").exists()
    assert not (idx_dir / "embed_cache" / "embeddings.sqlite3-shm").exists()
    assert not (idx_dir / "embed_cache" / "embeddings.sqlite3-journal").exists()
    assert (idx_dir / "chunks.jsonl").read_bytes() == chunks_bytes

    # When all 4 files already exist and are non-empty, skip download.
    download_calls.clear()
    skipped = bootstrap_index_from_hf(
        idx_dir,
        repo_id="owner/ds",
        token="hf_tok123",
        api=_FakeApi(private=True),
        download_fn=_fake_download,
    )
    assert skipped is False
    assert download_calls == []

    # SHA-256 mismatch aborts without overwriting existing chunks.jsonl.
    bad_dir = tmp_path / "bad_idx"
    bad_dir.mkdir()
    (bad_dir / "chunks.jsonl").write_bytes(b"sentinel")
    (src_dir / "index_meta.json").write_text(
        json.dumps({"chunks_sha256": "0" * 64}), encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="SHA-256"):
        bootstrap_index_from_hf(
            bad_dir,
            repo_id="owner/ds",
            token="hf_tok123",
            api=_FakeApi(private=True),
            download_fn=_fake_download,
        )
    assert (bad_dir / "chunks.jsonl").read_bytes() == b"sentinel"

    # Non-dict JSON in index_meta.json (e.g. []) fails before overwriting local files.
    (src_dir / "index_meta.json").write_text("[]", encoding="utf-8")
    with pytest.raises(RuntimeError, match="JSON object"):
        bootstrap_index_from_hf(
            bad_dir,
            repo_id="owner/ds",
            token="hf_tok123",
            api=_FakeApi(private=True),
            download_fn=_fake_download,
        )
    assert (bad_dir / "chunks.jsonl").read_bytes() == b"sentinel"


def test_feedback_batch_syncer_guards_requeue_min_interval_and_close() -> None:
    api = _FakeApi(private=True)
    syncer = FeedbackBatchSyncer(
        "owner/ds",
        "hf_secret_sync_token",
        flush_interval_s=60.0,
        batch_size=2,
        min_interval_s=10.0,
        api=api,
        start_worker=False,
    )
    try:
        # Empty flush is a 0-API-call no-op.
        assert syncer.flush_now(force=True) == (True, 0)
        assert api.uploads == []

        # Reject unexpected keys (e.g. raw question).
        with pytest.raises(ValueError, match="khóa"):
            syncer.enqueue({"message_id": "m1", "rating": "up", "question": "secret"})

        row1 = {
            "timestamp_utc": "2026-12-25T07:00:00+00:00",
            "message_id": "m1",
            "rating": "up",
            "comment": "ok",
        }
        row2 = {
            "timestamp_utc": "2026-12-25T07:00:01+00:00",
            "message_id": "m2",
            "rating": "down",
            "comment": None,
        }
        syncer.enqueue(row1)
        syncer.enqueue(row2)

        # Transient failure requeues FIFO and redacts token in status.
        api.fail_upload = True
        ok, count = syncer.flush_now(force=True)
        assert ok is False and count == 0
        st_err = syncer.status()
        assert st_err["feedback_pending_count"] == 2
        assert st_err["feedback_last_error"] is not None
        assert "hf_secret_sync_token" not in st_err["feedback_last_error"]

        # Subsequent success preserves FIFO order and clears error.
        api.fail_upload = False
        ok2, count2 = syncer.flush_now(force=True)
        assert ok2 is True and count2 == 2
        assert len(api.uploads) == 1
        path_in_repo, raw_bytes = api.uploads[0]
        assert path_in_repo.startswith("feedback/") and path_in_repo.endswith(".jsonl")
        lines = [json.loads(ln) for ln in raw_bytes.decode("utf-8").splitlines()]
        assert [ln["message_id"] for ln in lines] == ["m1", "m2"]
        assert syncer.status()["feedback_last_error"] is None
        assert syncer.status()["feedback_flushed_total"] == 2
    finally:
        syncer.close()

    # Shutdown race test: close() waits for in-flight upload and flushes newly queued row.
    race_api = _FakeApi(private=True)
    race_api.allow_upload_finish.clear()
    race_syncer = FeedbackBatchSyncer(
        "owner/ds",
        "hf_race",
        flush_interval_s=0.05,
        batch_size=1,
        min_interval_s=0.0,
        api=race_api,
        start_worker=True,
    )
    race_syncer.enqueue(row1)
    assert race_api.upload_started.wait(timeout=2.0)
    race_syncer.enqueue(row2)

    close_done = threading.Event()

    def _close() -> None:
        race_syncer.close(timeout_s=3.0)
        close_done.set()

    t = threading.Thread(target=_close)
    t.start()
    time.sleep(0.05)
    assert not close_done.is_set()
    race_api.allow_upload_finish.set()
    t.join(timeout=3.0)
    assert close_done.is_set()
    exported_ids = [
        json.loads(ln)["message_id"]
        for _, data in race_api.uploads
        for ln in data.decode("utf-8").splitlines()
    ]
    assert exported_ids == ["m1", "m2"]
    assert race_syncer.enqueue(row1) is False

    # min_interval_s enforces cooldown for force=False while force=True bypasses it.
    cd_api = _FakeApi(private=True)
    cd_syncer = FeedbackBatchSyncer(
        "owner/ds",
        "hf_cooldown",
        min_interval_s=60.0,
        max_pending=2,
        api=cd_api,
        start_worker=False,
    )
    try:
        cd_syncer.enqueue(row1)
        assert cd_syncer.flush_now(force=False) == (True, 1)
        cd_syncer.enqueue(row2)
        assert cd_syncer.flush_now(force=False) == (True, 0)
        assert cd_syncer.status()["feedback_pending_count"] == 1
        assert cd_syncer.flush_now(force=True) == (True, 1)

        # max_pending=2 trims oldest entry when overflowed.
        cd_syncer.enqueue(row1)
        cd_syncer.enqueue(row2)
        row3 = {**row2, "message_id": "m3"}
        cd_syncer.enqueue(row3)
        assert cd_syncer.status()["feedback_pending_count"] == 2
        assert cd_syncer.flush_now(force=True) == (True, 2)
        last_ids = [
            json.loads(ln)["message_id"]
            for ln in cd_api.uploads[-1][1].decode("utf-8").splitlines()
        ]
        assert last_ids == ["m2", "m3"]
    finally:
        cd_syncer.close()

    # Invalid init bounds fail fast.
    for bad_kw in (
        {"flush_interval_s": 0.0},
        {"flush_interval_s": float("nan")},
        {"batch_size": 0},
        {"batch_size": True},
        {"min_interval_s": -1.0},
        {"max_pending": 0},
        {"max_pending": False},
    ):
        with pytest.raises(ValueError):
            FeedbackBatchSyncer("owner/ds", "hf_bad", start_worker=False, **bad_kw)  # type: ignore[arg-type]


def test_embedder_and_reranker_warmup_safe_offline() -> None:
    with Embedder(
        "intfloat/multilingual-e5-small",
        encode_fn=lambda xs: [[1.0, 0.0] for _ in xs],
    ) as emb:
        emb.warmup()

    class _DummyModel:
        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [0.5 for _ in pairs]

    with CrossEncoderReranker(model=_DummyModel()) as rr:
        rr.warmup()


def test_feedback_endpoint_enqueues_and_admin_flush_status(tmp_path: Path) -> None:
    class _Ret:
        def retrieve(
            self, query: str, k: int = 30, cohort: int | None = None
        ) -> list[RetrievedChunk]:
            del query, k, cohort
            return [
                RetrievedChunk(
                    chunk=Chunk(
                        id="c:0",
                        doc_id="c",
                        text="Nội dung",
                        title="Quy chế",
                        issued_date=date(2025, 1, 1),
                    ),
                    score=0.9,
                )
            ]

    class _Llm:
        @property
        def model_id(self) -> str:
            return "fake/fb"

        def generate(
            self,
            messages: list[Message],
            tools: list[ToolSpec] | None = None,
        ) -> LLMResponse:
            del messages, tools
            return LLMResponse(
                text="ok [1]",
                tool_calls=[],
                latency_s=0.01,
                input_tokens=1,
                output_tokens=1,
                model=self.model_id,
            )

        def stream(self, messages: list[Message]) -> Iterator[str]:
            del messages
            yield "ok [1]"

    api = _FakeApi(private=True)
    syncer = FeedbackBatchSyncer(
        "owner/ds",
        "hf_adm_secret",
        api=api,
        start_worker=False,
    )
    cfg = Settings(_env_file=None, admin_token="adm-tok")
    app = create_app(
        pipeline=RagPipeline(retriever=_Ret(), llm=_Llm(), min_score=0.05),
        settings=cfg,
        feedback_path=tmp_path / "feedback.jsonl",
        feedback_syncer=syncer,
    )
    hdr = {"X-Admin-Token": "adm-tok"}
    try:
        with TestClient(app) as client:
            assert (
                client.post(
                    "/feedback",
                    json={"message_id": "no-consent", "rating": "up", "consent": False},
                ).status_code
                == 200
            )
            assert syncer.status()["feedback_pending_count"] == 0

            assert (
                client.post(
                    "/feedback",
                    json={
                        "message_id": "yes-consent",
                        "rating": "down",
                        "comment": "MSSV 2311005 góp ý",
                        "consent": True,
                    },
                ).status_code
                == 200
            )
            assert syncer.status()["feedback_pending_count"] == 1

            api.fail_upload = True
            fail_resp = client.post("/admin/flush-feedback", headers=hdr)
            assert fail_resp.status_code == 503
            assert fail_resp.headers.get("cache-control") == "no-store"
            assert "hf_adm_secret" not in fail_resp.text

            api.fail_upload = False
            ok_resp = client.post("/admin/flush-feedback", headers=hdr)
            assert ok_resp.status_code == 200
            assert ok_resp.json()["flushed_count"] == 1
            uploaded = json.loads(api.uploads[0][1].decode("utf-8"))
            assert "2311005" not in (uploaded["comment"] or "")
    finally:
        syncer.close()


def test_create_app_default_settings_do_not_inherit_host_hf_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf_host_leak_999")
    monkeypatch.setenv("HF_DATASET_REPO", "host-owner/host-repo")
    app = create_app()
    assert app.state.runtime_settings.hf_token is None
    assert app.state.runtime_settings.hf_dataset_repo is None


def test_lifespan_fails_fast_when_hf_dataset_repo_missing_token(tmp_path: Path) -> None:
    qdrant_dir = tmp_path / "qdrant"
    cfg = Settings(
        _env_file=None,
        gemini_api_key="k-gem",
        qdrant_url=str(qdrant_dir),
        index_dir=tmp_path,
        hf_dataset_repo="owner/private-ds",
        hf_token=None,
    )
    app = create_app(settings=cfg)
    with pytest.raises(ValueError, match="HF_TOKEN"):
        with TestClient(app):
            pass
    assert not qdrant_dir.exists()
    assert not (tmp_path / "embed_cache").exists()
