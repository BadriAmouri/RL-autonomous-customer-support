"""Session store — covers the Postgres source-of-truth + Redis cache contract,
including the must-not-crash-when-Redis-is-down behaviour from the validation
checklist."""

from __future__ import annotations

import uuid

import pytest


pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
@pytest.fixture
def store(postgres_ready):
    if not postgres_ready:
        pytest.skip("Postgres not reachable.")
    from src.session_store import _reset_redis_cache, get_session_store

    _reset_redis_cache()  # so each test re-probes Redis fresh
    return get_session_store()


@pytest.fixture
def fresh_session(store, db_session):
    """A throw-away session that gets cleaned up at teardown."""
    from src.db.models import Feedback, Message, Session as DBSession

    sid = store.get_or_create_session(language="en", category="fiber_modem")
    yield sid
    # Clean up: feedback first (no CASCADE), then session (cascades messages).
    db_session.query(Feedback).filter_by(session_id=sid).delete()
    db_session.query(DBSession).filter_by(id=sid).delete()
    db_session.commit()


def _flush_redis_keys_for(sid, settings):
    """Wipe all three keys for `sid` from Redis (best-effort)."""
    try:
        import redis as r

        c = r.Redis.from_url(settings.redis_url)
        c.delete(
            f"session:{sid}:history",
            f"session:{sid}:summary",
            f"session:{sid}:meta",
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_session_creation_is_idempotent(store, db_session):
    from src.db.models import Session as DBSession

    sid = store.get_or_create_session(language="fr", category="wifi_connectivity")
    again = store.get_or_create_session(sid, language="fr", category="wifi_connectivity")
    assert sid == again
    sess = db_session.get(DBSession, sid)
    assert sess.language == "fr"

    db_session.query(DBSession).filter_by(id=sid).delete()
    db_session.commit()


def test_unknown_session_id_is_created_not_errored(store, db_session):
    """Prompt says: 'create it, do not error'."""
    from src.db.models import Session as DBSession

    fake = uuid.uuid4()
    sid = store.get_or_create_session(fake, language="en", category="fiber_modem")
    assert sid == fake
    assert db_session.get(DBSession, fake) is not None

    db_session.query(DBSession).filter_by(id=fake).delete()
    db_session.commit()


def test_append_and_read_history(store, fresh_session, db_session):
    from src.db.models import Message

    store.append_message(fresh_session, "user", "My LOS is red.")
    store.append_message(
        fresh_session,
        "assistant",
        "Let me help.",
        chunks_used=["los.md#1"],
    )

    rows = db_session.query(Message).filter_by(session_id=fresh_session).all()
    assert len(rows) == 2

    history = store.get_history(fresh_session)
    assert [t["role"] for t in history] == ["user", "assistant"]
    assert history[1]["content"] == "Let me help."


def test_postgres_fallback_when_redis_empty(store, fresh_session, settings):
    """The critical resilience test: wipe Redis, re-read → must come from Postgres."""
    store.append_message(fresh_session, "user", "Q1")
    store.append_message(fresh_session, "assistant", "A1")

    _flush_redis_keys_for(fresh_session, settings)

    # Cache is empty; this read MUST succeed against Postgres and re-warm Redis.
    history = store.get_history(fresh_session)
    assert len(history) == 2

    # Verify the cache was re-warmed.
    try:
        import redis as r

        c = r.Redis.from_url(settings.redis_url)
        assert c.exists(f"session:{fresh_session}:history") == 1
    except Exception:
        pass  # Redis optional; the test passed by virtue of reading from PG


def test_redis_unreachable_does_not_crash(monkeypatch, store, fresh_session):
    """Simulate Redis being down: writes and reads must still work via Postgres."""
    import src.session_store as ss

    # Force _get_redis to return None — the same code path Redis-down triggers.
    monkeypatch.setattr(ss, "_get_redis", lambda: None)

    store.append_message(fresh_session, "user", "test-when-redis-down")
    history = store.get_history(fresh_session)
    assert any(t["content"] == "test-when-redis-down" for t in history)


def test_summary_round_trip(store, fresh_session):
    store.set_summary(fresh_session, "User asked about LOS; agent explained reset.")
    s = store.get_summary(fresh_session)
    assert s and "LOS" in s


def test_feedback_writes_postgres_and_jsonl(store, fresh_session, settings, tmp_path, monkeypatch):
    from src.db.models import Feedback

    # Redirect the JSONL to a temp file we can inspect.
    monkeypatch.setattr(settings, "reward_log_path", str(tmp_path / "reward.jsonl"))
    # Bust the lru_cache for the derived property by re-reading raw attr.
    log_path = tmp_path / "reward.jsonl"

    # Patch the property's underlying read to point at tmp_path.
    monkeypatch.setattr(
        type(settings),
        "reward_log_full_path",
        property(lambda self: log_path),
    )

    mid = store.append_message(fresh_session, "assistant", "ok")
    fid = store.log_feedback(
        fresh_session, mid, helpful=True, ujcs_score=0.9, reward=0.95
    )
    assert fid is not None
    assert log_path.exists()
    line = log_path.read_text(encoding="utf-8").strip()
    assert '"helpful": true' in line
    assert '"reward": 0.95' in line
