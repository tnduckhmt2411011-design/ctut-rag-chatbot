"""Private Hugging Face Dataset bootstrap and batched feedback sync.

Note: ``huggingface_hub`` is provided transitively by ``sentence-transformers`` in ``uv.lock``
(``0`` GPU packages) and is lazy-imported only when contacting Hugging Face Hub.
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ctut_rag.llm.base import sanitize_error_detail
from ctut_rag.retrieval.index_io import compute_file_sha256

# chunks.jsonl MUST stay last so an interrupted bootstrap never tricks subsequent restarts
# into treating a partial index directory as complete.
ALLOWLISTED_INDEX_FILES: tuple[str, ...] = (
    "index_meta.json",
    "bm25_tokens.json",
    "embed_cache/embeddings.sqlite3",
    "chunks.jsonl",
)
_ALLOWED_FEEDBACK_KEYS = frozenset({"timestamp_utc", "message_id", "rating", "comment"})
_HF_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])hf_[A-Za-z0-9]{12,}(?![A-Za-z0-9_])")
_HF_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_HF_PREFIX_SEG_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_repo_id(repo_id: str) -> str:
    """Validate safe ``owner/name`` Hugging Face dataset repository identifier."""
    cleaned = repo_id.strip() if isinstance(repo_id, str) else ""
    if not _HF_REPO_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"hf_dataset_repo không hợp lệ: {repo_id!r}")
    owner, repo = cleaned.split("/", 1)
    if owner in {".", ".."} or repo in {".", ".."}:
        raise ValueError(f"hf_dataset_repo không hợp lệ: {repo_id!r}")
    return cleaned


def validate_hf_prefix(prefix: str) -> str:
    """Validate safe relative POSIX path prefix inside a Hugging Face dataset."""
    cleaned = prefix.strip().strip("/") if isinstance(prefix, str) else ""
    if not cleaned:
        raise ValueError(f"Prefix HF không được rỗng: {prefix!r}")
    parts = cleaned.split("/")
    for part in parts:
        if not part or part in {".", ".."} or not _HF_PREFIX_SEG_RE.match(part):
            raise ValueError(f"Prefix HF không hợp lệ: {prefix!r}")
    return "/".join(parts)


def sanitize_hf_error(exc: Exception, *, token: str | None = None) -> str:
    """Redact ``hf_*`` patterns before truncation, plus explicit tokens and Bearer headers."""
    redacted = _HF_TOKEN_RE.sub("[REDACTED]", str(exc))
    return sanitize_error_detail(redacted, secret=token)


def _default_hf_api(token: str) -> Any:
    from huggingface_hub import HfApi

    return HfApi(token=token)


def ensure_private_dataset(
    repo_id: str,
    *,
    token: str,
    api: Any | None = None,
) -> None:
    """Fail-closed check ensuring the target Hugging Face dataset is strictly private."""
    safe_repo = validate_repo_id(repo_id)
    cleaned_token = token.strip() if isinstance(token, str) else ""
    if not cleaned_token:
        raise ValueError("HF_TOKEN không được rỗng.")
    client = api if api is not None else _default_hf_api(cleaned_token)
    try:
        info = client.dataset_info(safe_repo, token=cleaned_token)
    except Exception as exc:
        detail = sanitize_hf_error(exc, token=cleaned_token)
        raise RuntimeError(f"Không thể xác minh dataset Hugging Face: {detail}") from None
    if getattr(info, "private", False) is not True:
        raise RuntimeError(
            "Dataset Hugging Face bắt buộc phải ở chế độ private để bảo vệ dữ liệu."
        )


def snapshot_sqlite_db(src_path: Path, dst_path: Path) -> int:
    """Create a consistent single-file rollback-journal snapshot of a SQLite WAL database."""
    if not src_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy SQLite cache: {src_path}")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in (dst_path, Path(f"{dst_path}-wal"), Path(f"{dst_path}-shm")):
        stale.unlink(missing_ok=True)

    try:
        src_conn: sqlite3.Connection | None = None
        dst_conn: sqlite3.Connection | None = None
        try:
            src_conn = sqlite3.connect(str(src_path), timeout=30.0)
            dst_conn = sqlite3.connect(str(dst_path), timeout=30.0)
            src_conn.backup(dst_conn)
            dst_conn.execute("PRAGMA journal_mode=DELETE")
            dst_conn.commit()
        finally:
            if dst_conn is not None:
                dst_conn.close()
            if src_conn is not None:
                src_conn.close()

        check_conn: sqlite3.Connection | None = None
        try:
            check_conn = sqlite3.connect(str(dst_path), timeout=30.0)
            integrity = check_conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise RuntimeError(f"SQLite snapshot integrity_check thất bại: {integrity!r}")
            row = check_conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()
            count = int(row[0]) if row else 0
            if count <= 0:
                raise RuntimeError("SQLite snapshot của embeddings.sqlite3 rỗng.")
        finally:
            if check_conn is not None:
                check_conn.close()
    except Exception:
        dst_path.unlink(missing_ok=True)
        raise

    return count


def _atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f"{dst.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    tmp_path = dst.parent / tmp_name
    try:
        shutil.copyfile(src, tmp_path)
        tmp_path.replace(dst)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def bootstrap_index_from_hf(
    index_dir: Path,
    *,
    repo_id: str,
    token: str,
    prefix: str = "index",
    verify_private: bool = True,
    api: Any | None = None,
    download_fn: Callable[..., str] | None = None,
) -> bool:
    """Download allowlisted index artifacts from a private HF dataset if any file is missing."""
    safe_repo = validate_repo_id(repo_id)
    safe_prefix = validate_hf_prefix(prefix)
    cleaned_token = token.strip() if isinstance(token, str) else ""
    if not cleaned_token:
        raise ValueError("HF_TOKEN không được rỗng.")

    if all(
        (index_dir / rel).is_file() and (index_dir / rel).stat().st_size > 0
        for rel in ALLOWLISTED_INDEX_FILES
    ):
        return False

    if verify_private:
        ensure_private_dataset(safe_repo, token=cleaned_token, api=api)

    if download_fn is None:
        from huggingface_hub import hf_hub_download

        downloader: Callable[..., str] = hf_hub_download
    else:
        downloader = download_fn

    with tempfile.TemporaryDirectory(prefix="ctut_hf_index_") as tmp_root:
        downloaded_paths: dict[str, Path] = {}
        try:
            for rel in ALLOWLISTED_INDEX_FILES:
                remote_path = f"{safe_prefix}/{rel}"
                local_path = downloader(
                    repo_id=safe_repo,
                    repo_type="dataset",
                    filename=remote_path,
                    token=cleaned_token,
                    cache_dir=tmp_root,
                )
                downloaded_paths[rel] = Path(local_path)
        except Exception as exc:
            detail = sanitize_hf_error(exc, token=cleaned_token)
            raise RuntimeError(f"Không thể tải chỉ mục từ Hugging Face: {detail}") from None

        meta_path = downloaded_paths["index_meta.json"]
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"index_meta.json tải về không hợp lệ: {exc}") from None
        if not isinstance(meta, dict):
            raise RuntimeError("index_meta.json tải về phải là JSON object.")
        expected_sha = meta.get("chunks_sha256")
        if isinstance(expected_sha, str) and expected_sha.strip():
            actual_sha = compute_file_sha256(downloaded_paths["chunks.jsonl"])
            if actual_sha != expected_sha.strip().lower():
                raise RuntimeError(
                    "Kiểm tra SHA-256 của chunks.jsonl thất bại; hủy cập nhật chỉ mục."
                )

        # Remove stale SQLite sidecars before replacing embeddings.sqlite3.
        for sidecar in (
            "embeddings.sqlite3-wal",
            "embeddings.sqlite3-shm",
            "embeddings.sqlite3-journal",
        ):
            (index_dir / "embed_cache" / sidecar).unlink(missing_ok=True)

        # ALLOWLISTED_INDEX_FILES ends with chunks.jsonl so partial writes re-trigger bootstrap.
        for rel in ALLOWLISTED_INDEX_FILES:
            _atomic_copy(downloaded_paths[rel], index_dir / rel)

    return True


class FeedbackBatchSyncer:
    """Thread-safe batch uploader persisting redacted feedback JSONL to a private HF dataset."""

    def __init__(
        self,
        repo_id: str,
        token: str,
        *,
        prefix: str = "feedback",
        flush_interval_s: float = 30.0,
        batch_size: int = 10,
        min_interval_s: float = 10.0,
        max_pending: int = 5000,
        api: Any | None = None,
        start_worker: bool = True,
    ) -> None:
        self._repo_id = validate_repo_id(repo_id)
        cleaned_token = token.strip() if isinstance(token, str) else ""
        if not cleaned_token:
            raise ValueError("HF_TOKEN không được rỗng.")
        self._token = cleaned_token
        self._prefix = validate_hf_prefix(prefix)
        if (
            isinstance(flush_interval_s, bool)
            or not isinstance(flush_interval_s, (int, float))
            or not math.isfinite(float(flush_interval_s))
            or float(flush_interval_s) <= 0.0
        ):
            raise ValueError("flush_interval_s phải là số thực hữu hạn > 0.")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError("batch_size phải là số nguyên >= 1.")
        if (
            isinstance(min_interval_s, bool)
            or not isinstance(min_interval_s, (int, float))
            or not math.isfinite(float(min_interval_s))
            or float(min_interval_s) < 0.0
        ):
            raise ValueError("min_interval_s phải là số thực hữu hạn >= 0.")
        if isinstance(max_pending, bool) or not isinstance(max_pending, int) or max_pending < 1:
            raise ValueError("max_pending phải là số nguyên >= 1.")
        self._flush_interval_s = float(flush_interval_s)
        self._batch_size = batch_size
        self._min_interval_s = float(min_interval_s)
        self._max_pending = max_pending
        self._api = api if api is not None else _default_hf_api(cleaned_token)

        self._instance_id = uuid.uuid4().hex[:8]
        self._seq = 0
        self._flushed_total = 0
        self._last_flush_utc: str | None = None
        self._last_error: str | None = None
        self._last_commit_mono = 0.0
        self._closed = False

        self._queue_lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._pending: deque[dict[str, Any]] = deque()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._worker: threading.Thread | None = None

        if start_worker:
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="ctut-feedback-syncer",
                daemon=True,
            )
            self._worker.start()

    def enqueue(self, row: dict[str, Any]) -> bool:
        """Queue a pre-redacted 4-key feedback record for asynchronous batch upload."""
        if not isinstance(row, dict) or set(row.keys()) != _ALLOWED_FEEDBACK_KEYS:
            raise ValueError(
                "Bản ghi feedback đồng bộ chỉ được chứa đúng 4 khóa allowlist đã lọc PII."
            )
        should_wake = False
        with self._queue_lock:
            if self._closed:
                return False
            if len(self._pending) >= self._max_pending:
                self._pending.popleft()
            self._pending.append(dict(row))
            if len(self._pending) >= self._batch_size:
                should_wake = True
        if should_wake:
            self._wake_event.set()
        return True

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=self._flush_interval_s)
            self._wake_event.clear()
            while not self._stop_event.is_set():
                if self._min_interval_s > 0.0 and self._last_commit_mono > 0.0:
                    remaining = self._min_interval_s - (time.monotonic() - self._last_commit_mono)
                    if remaining > 0.0:
                        if self._stop_event.wait(timeout=remaining):
                            return
                        continue
                break
            if self._stop_event.is_set():
                break
            self.flush_now(force=False)

    def flush_now(self, *, force: bool = True) -> tuple[bool, int]:
        """Upload all pending feedback records in one unique JSONL batch file."""
        with self._flush_lock:
            if not force and self._min_interval_s > 0.0 and self._last_commit_mono > 0.0:
                if time.monotonic() - self._last_commit_mono < self._min_interval_s:
                    return True, 0
            with self._queue_lock:
                if not self._pending:
                    return True, 0
                batch = list(self._pending)
                self._pending.clear()
                self._seq += 1
                seq = self._seq

            now_utc = datetime.now(UTC)
            day_str = now_utc.strftime("%Y-%m-%d")
            stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
            remote_path = (
                f"{self._prefix}/{day_str}/batch_{stamp}_{self._instance_id}_{seq:04d}.jsonl"
            )
            jsonl_text = "\n".join(json.dumps(item, ensure_ascii=False) for item in batch) + "\n"
            payload = jsonl_text.encode("utf-8")
            try:
                self._api.upload_file(
                    path_or_fileobj=io.BytesIO(payload),
                    path_in_repo=remote_path,
                    repo_id=self._repo_id,
                    repo_type="dataset",
                    token=self._token,
                    commit_message=f"feedback batch {stamp} ({len(batch)} rows)",
                )
            except Exception as exc:
                safe_err = sanitize_hf_error(exc, token=self._token)
                with self._queue_lock:
                    restored = batch + list(self._pending)
                    if len(restored) > self._max_pending:
                        restored = restored[-self._max_pending :]
                    self._pending = deque(restored)
                    self._last_error = safe_err
                self._last_commit_mono = time.monotonic()
                return False, 0

            with self._queue_lock:
                self._flushed_total += len(batch)
                self._last_flush_utc = now_utc.isoformat()
                self._last_error = None
            self._last_commit_mono = time.monotonic()
            return True, len(batch)

    def status(self) -> dict[str, Any]:
        """Return content-free operational status for ``GET /admin/status``."""
        with self._queue_lock:
            return {
                "feedback_sync_enabled": True,
                "feedback_pending_count": len(self._pending),
                "feedback_flushed_total": self._flushed_total,
                "feedback_last_flush_utc": self._last_flush_utc,
                "feedback_last_error": self._last_error,
            }

    def close(self, timeout_s: float = 10.0) -> None:
        """Stop background worker, wait for any in-flight upload, and perform final flush."""
        with self._queue_lock:
            self._closed = True
        self._stop_event.set()
        self._wake_event.set()
        if self._worker is not None and self._worker.is_alive():
            self._worker.join(timeout=timeout_s)
        self.flush_now(force=True)
