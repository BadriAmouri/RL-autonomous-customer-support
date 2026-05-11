"""Session store — Postgres is the source of truth, Redis is a speed cache.

Contract (Rule 1 of the implementation prompt):
  - Every write goes to Postgres FIRST, then Redis is updated.
  - Every read checks Redis first; on miss, the API queries Postgres and
    re-warms the cache.
  - If Redis is unreachable for any reason (container stopped, key expired,
    TCP error), reads and writes continue against Postgres. No exception is
    ever raised to the caller because of a Redis failure.

Redis key schema (per P26_RAG_Strategy.md §"Redis Key Schema"):
  session:{id}:history   →  JSON list of the last K turns         TTL 2h
  session:{id}:summary   →  LLM-generated summary string          TTL 24h
  session:{id}:meta      →  JSON {language, category}             TTL 2h
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402
from src.db.connection import session_scope  # noqa: E402
from src.db.models import Feedback, Message, Session as DBSession  # noqa: E402

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Redis — lazy, optional, failure-tolerant
# ---------------------------------------------------------------------------
_redis = None


def _get_redis():
    """Return a Redis client, or None if Redis is unreachable.

    Never raises. The caller decides what to do on None (almost always:
    fall through to Postgres, log a warning).
    """
    global _redis
    if _redis is not None:
        return _redis
    try:
        import redis as redis_lib

        client = redis_lib.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        client.ping()
        _redis = client
        return _redis
    except Exception as e:
        log.warning("Redis unreachable (%s). Cache disabled; using Postgres only.", e)
        return None


def _reset_redis_cache():
    """For tests — drop the cached connection so the next call re-probes."""
    global _redis
    _redis = None


def _h_key(sid: uuid.UUID) -> str:
    return f"session:{sid}:history"


def _s_key(sid: uuid.UUID) -> str:
    return f"session:{sid}:summary"


def _m_key(sid: uuid.UUID) -> str:
    return f"session:{sid}:meta"


# ---------------------------------------------------------------------------
# Session store
# ---------------------------------------------------------------------------
class SessionStore:
    """All session reads and writes flow through here."""

    # ----- Session lifecycle --------------------------------------------
    def get_or_create_session(
        self,
        session_id: uuid.UUID | str | None = None,
        language: str | None = None,
        category: str | None = None,
    ) -> uuid.UUID:
        """Return the session_id, creating the row if it doesn't exist.

        Per the implementation prompt ("if a session_id is provided that does
        not exist in Postgres → create it, do not error"), we never raise on
        a missing id — we insert it.
        """
        sid = (
            session_id
            if isinstance(session_id, uuid.UUID)
            else uuid.UUID(str(session_id))
            if session_id
            else None
        )

        with session_scope() as db:
            if sid is not None:
                existing = db.get(DBSession, sid)
                if existing:
                    # Refresh metadata if the caller provided new values.
                    if language and existing.language != language:
                        existing.language = language
                    if category and existing.category != category:
                        existing.category = category
                    existing.updated_at = datetime.now(timezone.utc)
                    db.flush()
                    final_id = existing.id
                else:
                    new = DBSession(id=sid, language=language, category=category)
                    db.add(new)
                    db.flush()
                    final_id = new.id
            else:
                new = DBSession(language=language, category=category)
                db.add(new)
                db.flush()
                final_id = new.id

        # Best-effort cache the meta. Failures are silent (Redis optional).
        self._cache_meta(final_id, language, category)
        return final_id

    # ----- Messages -----------------------------------------------------
    def append_message(
        self,
        session_id: uuid.UUID,
        role: str,
        content: str,
        layer_path: str | None = None,
        chunks_used: list | dict | None = None,
    ) -> uuid.UUID:
        """Write a turn. Postgres FIRST, then Redis cache update."""
        if role not in ("user", "assistant"):
            raise ValueError(f"Invalid role {role!r}. Must be user|assistant.")

        # 1. Postgres write — source of truth.
        with session_scope() as db:
            msg = Message(
                session_id=session_id,
                role=role,
                content=content,
                layer_path=layer_path,
                chunks_used=chunks_used,
            )
            db.add(msg)
            db.flush()
            mid = msg.id
            # Bump session.updated_at so we know it's active.
            sess = db.get(DBSession, session_id)
            if sess:
                sess.updated_at = datetime.now(timezone.utc)

        # 2. Redis cache update — best-effort, non-fatal.
        self._cache_append_history(
            session_id, {"role": role, "content": content}
        )
        return mid

    # ----- History ------------------------------------------------------
    def get_history(self, session_id: uuid.UUID, k: int | None = None) -> list[dict]:
        """Return the last K turns. Redis first, Postgres on miss."""
        limit = k or settings.history_k_turns

        # 1. Try Redis.
        r = _get_redis()
        if r is not None:
            try:
                raw = r.get(_h_key(session_id))
                if raw:
                    cached = json.loads(raw)
                    return cached[-limit:]
            except Exception as e:
                log.warning("Redis read failed (%s) — falling back to Postgres.", e)

        # 2. Postgres fallback (always works; sessions live here permanently).
        with session_scope() as db:
            rows = (
                db.query(Message)
                .filter_by(session_id=session_id)
                .order_by(Message.timestamp.desc())
                .limit(limit)
                .all()
            )
        history = [{"role": m.role, "content": m.content} for m in reversed(rows)]

        # 3. Re-warm the cache so the next read is fast.
        self._write_history_cache(session_id, history)
        return history

    # ----- Summary ------------------------------------------------------
    def get_summary(self, session_id: uuid.UUID) -> str | None:
        r = _get_redis()
        if r is not None:
            try:
                v = r.get(_s_key(session_id))
                if v is not None:
                    return v or None
            except Exception as e:
                log.warning("Redis read failed (%s); falling back to Postgres.", e)

        with session_scope() as db:
            sess = db.get(DBSession, session_id)
            summary = sess.summary if sess else None

        if summary is not None:
            self._write_summary_cache(session_id, summary)
        return summary

    def set_summary(self, session_id: uuid.UUID, summary: str) -> None:
        """Persist a new summary. Postgres first, then Redis."""
        with session_scope() as db:
            sess = db.get(DBSession, session_id)
            if sess is None:
                raise LookupError(f"No session {session_id} to summarise.")
            sess.summary = summary
            sess.updated_at = datetime.now(timezone.utc)

        self._write_summary_cache(session_id, summary)

    # ----- Feedback (L4) ------------------------------------------------
    def log_feedback(
        self,
        session_id: uuid.UUID,
        message_id: uuid.UUID | None,
        helpful: bool,
        ujcs_score: float | None = None,
        reward: float | None = None,
        extra_jsonl_fields: dict | None = None,
    ) -> uuid.UUID:
        """Write a feedback row to Postgres AND mirror to reward_log.jsonl."""
        with session_scope() as db:
            fb = Feedback(
                session_id=session_id,
                message_id=message_id,
                helpful=helpful,
                ujcs_score=ujcs_score,
                reward=reward,
            )
            db.add(fb)
            db.flush()
            fid = fb.id
            ts = fb.timestamp

        # JSONL mirror — Phase-1 console convenience (Strategy §Reward Storage).
        try:
            path = settings.reward_log_full_path
            path.parent.mkdir(parents=True, exist_ok=True)
            line: dict[str, Any] = {
                "feedback_id": str(fid),
                "session_id": str(session_id),
                "message_id": str(message_id) if message_id else None,
                "helpful": helpful,
                "ujcs": ujcs_score,
                "reward": reward,
                "timestamp": ts.isoformat() if ts else None,
            }
            if extra_jsonl_fields:
                line.update(extra_jsonl_fields)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        except Exception as e:
            log.warning("Could not write to reward_log.jsonl: %s", e)

        return fid

    # ---- Cache helpers (all silent on Redis failures) ------------------
    def _cache_meta(
        self,
        session_id: uuid.UUID,
        language: str | None,
        category: str | None,
    ) -> None:
        r = _get_redis()
        if r is None:
            return
        try:
            r.setex(
                _m_key(session_id),
                settings.redis_ttl_history,
                json.dumps({"language": language, "category": category}),
            )
        except Exception as e:
            log.warning("Redis meta write failed: %s", e)

    def _write_history_cache(
        self, session_id: uuid.UUID, history: list[dict]
    ) -> None:
        r = _get_redis()
        if r is None:
            return
        try:
            r.setex(
                _h_key(session_id),
                settings.redis_ttl_history,
                json.dumps(history, ensure_ascii=False),
            )
        except Exception as e:
            log.warning("Redis history write failed: %s", e)

    def _cache_append_history(
        self, session_id: uuid.UUID, turn: dict
    ) -> None:
        """Append a single turn to the cached history, trimming to K."""
        r = _get_redis()
        if r is None:
            return
        try:
            raw = r.get(_h_key(session_id))
            history = json.loads(raw) if raw else []
            history.append(turn)
            history = history[-settings.history_k_turns :]
            r.setex(
                _h_key(session_id),
                settings.redis_ttl_history,
                json.dumps(history, ensure_ascii=False),
            )
        except Exception as e:
            log.warning("Redis history append failed: %s", e)

    def _write_summary_cache(self, session_id: uuid.UUID, summary: str) -> None:
        r = _get_redis()
        if r is None:
            return
        try:
            r.setex(_s_key(session_id), settings.redis_ttl_summary, summary)
        except Exception as e:
            log.warning("Redis summary write failed: %s", e)


# Process-wide singleton.
_store: SessionStore | None = None


def get_session_store() -> SessionStore:
    global _store
    if _store is None:
        _store = SessionStore()
    return _store
