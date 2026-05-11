"""Integration tests for the Postgres layer.

Requires `docker compose up -d postgres` and `alembic upgrade head` to have
been run. Tests skip cleanly if Postgres is unreachable.
"""

from __future__ import annotations

import uuid

import pytest


pytestmark = pytest.mark.integration


def test_connection_round_trip(db_session):
    from sqlalchemy import text

    result = db_session.execute(text("SELECT 1")).scalar()
    assert result == 1


def test_tables_exist(db_session):
    from sqlalchemy import inspect

    insp = inspect(db_session.get_bind())
    tables = set(insp.get_table_names())
    assert {"sessions", "messages", "feedback"}.issubset(tables)


def test_insert_session_and_messages(db_session, ephemeral_session):
    from src.db.models import Message, Session as DBSession

    sid = ephemeral_session.id
    db_session.add_all(
        [
            Message(session_id=sid, role="user", content="My LOS is red."),
            Message(
                session_id=sid,
                role="assistant",
                content="Let me help with that.",
                chunks_used=["los.md#1", "ont.md#3"],
            ),
        ]
    )
    db_session.commit()

    rows = (
        db_session.query(Message)
        .filter_by(session_id=sid)
        .order_by(Message.timestamp)
        .all()
    )
    assert len(rows) == 2
    assert rows[0].role == "user"
    assert rows[1].chunks_used == ["los.md#1", "ont.md#3"]


def test_role_check_constraint(db_session, ephemeral_session):
    from sqlalchemy.exc import IntegrityError

    from src.db.models import Message

    db_session.add(Message(session_id=ephemeral_session.id, role="bot", content="x"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_cascade_delete_messages(db_session):
    from src.db.models import Message, Session as DBSession

    s = DBSession(language="fr", category="wifi_connectivity")
    db_session.add(s)
    db_session.commit()
    sid = s.id

    db_session.add(Message(session_id=sid, role="user", content="bonjour"))
    db_session.commit()
    assert db_session.query(Message).filter_by(session_id=sid).count() == 1

    db_session.query(DBSession).filter_by(id=sid).delete()
    db_session.commit()
    # ON DELETE CASCADE wipes the message
    assert db_session.query(Message).filter_by(session_id=sid).count() == 0


def test_feedback_persistence(db_session, ephemeral_session):
    from src.db.models import Feedback, Message

    m = Message(session_id=ephemeral_session.id, role="assistant", content="ok")
    db_session.add(m)
    db_session.commit()

    fb = Feedback(
        session_id=ephemeral_session.id,
        message_id=m.id,
        helpful=True,
        ujcs_score=0.87,
        reward=0.92,
    )
    db_session.add(fb)
    db_session.commit()

    loaded = db_session.query(Feedback).filter_by(id=fb.id).one()
    assert loaded.helpful is True
    assert abs(loaded.reward - 0.92) < 1e-9
