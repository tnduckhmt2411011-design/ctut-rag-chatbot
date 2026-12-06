import math
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from ctut_rag._validation import require_int
from ctut_rag.llm.base import Message


@dataclass(slots=True)
class _SessionEntry:
    updated_at: float
    messages: list[Message] = field(default_factory=list)


class SessionStore:
    """Thread-safe in-memory conversation store with TTL expiry and oldest-session eviction."""

    def __init__(
        self,
        ttl_seconds: int = 1800,
        max_sessions: int = 1000,
        max_messages: int = 10,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if require_int(ttl_seconds, name="ttl_seconds") < 1:
            raise ValueError(f"ttl_seconds phải >= 1, nhận {ttl_seconds!r}.")
        if require_int(max_sessions, name="max_sessions") < 1:
            raise ValueError(f"max_sessions phải >= 1, nhận {max_sessions!r}.")
        if require_int(max_messages, name="max_messages") < 1:
            raise ValueError(f"max_messages phải >= 1, nhận {max_messages!r}.")

        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self.max_messages = max_messages
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: OrderedDict[str, _SessionEntry] = OrderedDict()

    def _resolve_now(self, now: float | None) -> float:
        if now is None:
            return float(self._clock())
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
            raise ValueError(f"now phải là số thực hữu hạn, nhận {now!r}.")
        return float(now)

    def _is_expired(self, entry: _SessionEntry, current_time: float) -> bool:
        return (current_time - entry.updated_at) >= self.ttl_seconds

    def _purge_expired_locked(self, current_time: float) -> int:
        expired_ids = [
            sid for sid, entry in self._sessions.items() if self._is_expired(entry, current_time)
        ]
        for sid in expired_ids:
            del self._sessions[sid]
        return len(expired_ids)

    @staticmethod
    def _copy_messages(messages: Sequence[Message]) -> list[Message]:
        return [Message(role=m.role, content=m.content) for m in messages]

    def _allocate_session_id_locked(self) -> str:
        session_id = secrets.token_urlsafe(16)
        while session_id in self._sessions:
            session_id = secrets.token_urlsafe(16)
        return session_id

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def purge_expired(self, now: float | None = None) -> int:
        """Remove all sessions whose TTL has elapsed and return the number removed."""
        current_time = self._resolve_now(now)
        with self._lock:
            return self._purge_expired_locked(current_time)

    def new_session(self, now: float | None = None) -> str:
        """Allocate a fresh server-issued session ID, evicting oldest if at capacity."""
        current_time = self._resolve_now(now)
        with self._lock:
            self._purge_expired_locked(current_time)
            while len(self._sessions) >= self.max_sessions:
                self._sessions.popitem(last=False)
            session_id = self._allocate_session_id_locked()
            self._sessions[session_id] = _SessionEntry(updated_at=current_time)
            return session_id

    def has_session(self, session_id: str, now: float | None = None) -> bool:
        """Return True iff ``session_id`` exists and has not expired."""
        if not isinstance(session_id, str) or not session_id:
            return False
        current_time = self._resolve_now(now)
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return False
            if self._is_expired(entry, current_time):
                del self._sessions[session_id]
                return False
            return True

    def get_if_active(
        self,
        session_id: str,
        *,
        purge: bool = True,
        now: float | None = None,
    ) -> list[Message] | None:
        """Atomically purge expired sessions and return a deep copy of messages if active."""
        current_time = self._resolve_now(now)
        with self._lock:
            if purge:
                self._purge_expired_locked(current_time)
            if not isinstance(session_id, str) or not session_id:
                return None
            entry = self._sessions.get(session_id)
            if entry is None:
                return None
            if self._is_expired(entry, current_time):
                del self._sessions[session_id]
                return None
            return self._copy_messages(entry.messages)

    def get(self, session_id: str, now: float | None = None) -> list[Message]:
        """Return a deep copy of stored messages for ``session_id``, or ``[]`` if missing."""
        loaded = self.get_if_active(session_id, purge=False, now=now)
        return loaded if loaded is not None else []

    def record_turn(
        self,
        session_id: str | None,
        messages: Sequence[Message],
        now: float | None = None,
    ) -> str:
        """Atomically append a full turn; allocates a fresh ID if session is missing/expired."""
        if not messages:
            raise ValueError("Danh sách tin nhắn cần lưu không được rỗng.")
        validated: list[Message] = []
        for msg in messages:
            if msg.role not in ("user", "assistant"):
                raise ValueError(
                    f"Chỉ lưu tin nhắn user/assistant trong session, nhận {msg.role!r}."
                )
            cleaned_content = msg.content.strip()
            if not cleaned_content:
                raise ValueError("Nội dung tin nhắn lưu vào session không được rỗng.")
            validated.append(Message(role=msg.role, content=cleaned_content))

        current_time = self._resolve_now(now)
        with self._lock:
            self._purge_expired_locked(current_time)
            entry = (
                self._sessions.get(session_id)
                if isinstance(session_id, str) and session_id
                else None
            )
            if entry is None:
                while len(self._sessions) >= self.max_sessions:
                    self._sessions.popitem(last=False)
                active_id = self._allocate_session_id_locked()
                entry = _SessionEntry(updated_at=current_time)
                self._sessions[active_id] = entry
            else:
                active_id = session_id  # type: ignore[assignment]
            entry.messages.extend(validated)
            if len(entry.messages) > self.max_messages:
                entry.messages = entry.messages[-self.max_messages :]
            entry.updated_at = current_time
            self._sessions.move_to_end(active_id)
            return active_id

    def append(self, session_id: str, msg: Message, now: float | None = None) -> None:
        """Append a validated user/assistant message and keep only the last ``max_messages``."""
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id không được rỗng.")
        if msg.role not in ("user", "assistant"):
            raise ValueError(f"Chỉ lưu tin nhắn user/assistant trong session, nhận {msg.role!r}.")
        cleaned_content = msg.content.strip()
        if not cleaned_content:
            raise ValueError("Nội dung tin nhắn lưu vào session không được rỗng.")

        current_time = self._resolve_now(now)
        stored_msg = Message(role=msg.role, content=cleaned_content)
        with self._lock:
            self._purge_expired_locked(current_time)
            entry = self._sessions.get(session_id)
            if entry is None:
                while len(self._sessions) >= self.max_sessions:
                    self._sessions.popitem(last=False)
                entry = _SessionEntry(updated_at=current_time)
                self._sessions[session_id] = entry
            entry.messages.append(stored_msg)
            if len(entry.messages) > self.max_messages:
                entry.messages = entry.messages[-self.max_messages :]
            entry.updated_at = current_time
            self._sessions.move_to_end(session_id)
