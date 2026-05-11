"""Shared pytest fixtures and helpers.

Most fixtures are gated behind integration / slow markers so a `pytest` run
with no markers stays fast and offline.
"""

from __future__ import annotations

import socket
import sys
import uuid
from pathlib import Path
from typing import Iterator

import pytest

# Make `config` and `src.*` importable regardless of where pytest is launched.
RAG_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAG_ROOT))


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    """Return True iff a TCP connection to (host, port) succeeds quickly."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Service availability fixtures — skip integration tests cleanly if a service
# is down, instead of letting the test crash mid-way.
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def settings():
    from config import settings as s

    return s


@pytest.fixture(scope="session")
def postgres_ready(settings) -> bool:
    return _port_open(settings.postgres_host, settings.postgres_port)


@pytest.fixture(scope="session")
def redis_ready(settings) -> bool:
    return _port_open(settings.redis_host, settings.redis_port)


@pytest.fixture(scope="session")
def qdrant_ready(settings) -> bool:
    return _port_open(settings.qdrant_host, settings.qdrant_port)


@pytest.fixture(scope="session")
def db_engine(postgres_ready, settings):
    if not postgres_ready:
        pytest.skip(
            f"Postgres not reachable at {settings.postgres_host}:{settings.postgres_port} "
            "— run `docker compose up -d postgres`."
        )
    from src.db.connection import get_engine

    return get_engine()


@pytest.fixture
def db_session(db_engine) -> Iterator:
    """A clean session that rolls back at the end of the test."""
    from sqlalchemy.orm import Session

    with Session(db_engine) as session:
        yield session
        session.rollback()


@pytest.fixture
def ephemeral_session(db_session):
    """Insert a Session row, yield it, then clean up.

    `messages` cascades on session delete; `feedback` does not (per the prompt's
    schema), so we delete it explicitly before removing the session.
    """
    from src.db.models import Feedback, Session as DBSession

    s = DBSession(language="en", category="fiber_modem")
    db_session.add(s)
    db_session.commit()
    sid = s.id
    yield s
    db_session.query(Feedback).filter_by(session_id=sid).delete()
    db_session.query(DBSession).filter_by(id=sid).delete()
    db_session.commit()
