import threading

import pytest

from ctut_rag.api.session import SessionStore
from ctut_rag.llm.base import Message


def test_session_expires_after_ttl() -> None:
    now = 1000.0
    store = SessionStore(ttl_seconds=60, max_sessions=10, max_messages=10, clock=lambda: now)

    sid = store.new_session()
    assert store.has_session(sid) is True
    store.append(sid, Message(role="user", content="Học phí CNTT?"))
    assert len(store.get(sid)) == 1

    # Still valid right before TTL
    now = 1059.5
    assert store.has_session(sid) is True
    assert len(store.get(sid)) == 1

    # Expired at exact TTL boundary (1000.0 + 60.0 == 1060.0)
    now = 1060.0
    assert store.has_session(sid) is False
    assert store.get(sid) == []
    assert store.get_if_active(sid) is None

    # purge_expired removes expired entries and returns count
    sid2 = store.new_session()
    store.append(sid2, Message(role="user", content="Hỏi mới"))
    now = 1120.0
    assert store.purge_expired() == 1
    assert store.purge_expired() == 0
    assert store.get(sid2) == []


def test_session_get_returns_deep_copy_and_record_turn_is_atomic() -> None:
    now = 100.0
    store = SessionStore(ttl_seconds=60, max_sessions=2, max_messages=6, clock=lambda: now)

    sid = store.record_turn(
        None,
        [Message(role="user", content="Hỏi 1"), Message(role="assistant", content="Đáp 1")],
    )
    snap = store.get_if_active(sid)
    assert snap is not None and len(snap) == 2
    # Mutating returned Message instance must not mutate internal store
    snap[0].content = "MUTATED"
    assert store.get(sid)[0].content == "Hỏi 1"

    # When TTL expires before record_turn, stale sid is NEVER revived (new sid issued)
    now = 160.0
    fresh_sid = store.record_turn(
        sid,
        [Message(role="user", content="Hỏi 2"), Message(role="assistant", content="Đáp 2")],
    )
    assert fresh_sid != sid
    assert store.has_session(sid) is False
    assert [m.content for m in store.get(fresh_sid)] == ["Hỏi 2", "Đáp 2"]

    # Concurrent record_turn calls on same session never interleave [u1, u2, a1, a2]
    now = 200.0
    shared_store = SessionStore(ttl_seconds=600, max_sessions=10, max_messages=20)
    shared_sid = shared_store.new_session()
    errors: list[Exception] = []

    def _turn_worker(i: int) -> None:
        try:
            shared_store.record_turn(
                shared_sid,
                [
                    Message(role="user", content=f"u-{i}"),
                    Message(role="assistant", content=f"a-{i}"),
                ],
            )
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_turn_worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    msgs = shared_store.get(shared_sid)
    assert len(msgs) == 12
    for idx in range(0, 12, 2):
        assert msgs[idx].role == "user"
        assert msgs[idx + 1].role == "assistant"
        assert msgs[idx].content.removeprefix("u-") == msgs[idx + 1].content.removeprefix("a-")


def test_session_keeps_last_n_messages() -> None:
    store = SessionStore(ttl_seconds=1800, max_sessions=10, max_messages=4)
    sid = store.new_session()
    for i in range(7):
        role = "user" if i % 2 == 0 else "assistant"
        store.append(sid, Message(role=role, content=f"msg-{i}"))

    history = store.get(sid)
    assert [m.content for m in history] == ["msg-3", "msg-4", "msg-5", "msg-6"]

    # Defensive copy: mutating returned list must not affect stored state
    history.clear()
    assert len(store.get(sid)) == 4


def test_session_evicts_oldest_beyond_max_sessions() -> None:
    now = 100.0
    store = SessionStore(ttl_seconds=1800, max_sessions=3, max_messages=10, clock=lambda: now)

    s1 = store.new_session()
    now += 1.0
    s2 = store.new_session()
    now += 1.0
    s3 = store.new_session()
    assert store.active_count == 3

    now += 1.0
    s4 = store.new_session()
    assert store.active_count == 3
    assert store.has_session(s1) is False
    assert store.has_session(s2) is True
    assert store.has_session(s3) is True
    assert store.has_session(s4) is True


def test_session_validates_bounds_and_thread_safety() -> None:
    with pytest.raises(ValueError):
        SessionStore(ttl_seconds=0)
    with pytest.raises(ValueError):
        SessionStore(ttl_seconds=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SessionStore(max_sessions=0)
    with pytest.raises(ValueError):
        SessionStore(max_messages=0)

    store = SessionStore(ttl_seconds=600, max_sessions=50, max_messages=6)
    sid = store.new_session()
    with pytest.raises(ValueError):
        store.append(sid, Message(role="system", content="forbidden"))
    with pytest.raises(ValueError):
        store.append(sid, Message(role="user", content="   "))

    errors: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            local_sid = store.new_session()
            for j in range(10):
                store.append(local_sid, Message(role="user", content=f"t{idx}-{j}"))
            _ = store.get(local_sid)
            store.purge_expired()
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert store.active_count <= 50
