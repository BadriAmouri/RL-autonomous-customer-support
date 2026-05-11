"""Engine + session factory.

Single shared engine for the process; sessions are created per-request via
`get_session()` or the `session_scope()` context manager.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

import sys
from pathlib import Path

# Allow `from config import settings` when this file is imported from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from config import settings  # noqa: E402


_engine: Engine | None = None
_SessionFactory: sessionmaker[OrmSession] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(
            settings.database_url,
            pool_pre_ping=True,
            future=True,
        )
    return _engine


def get_session_factory() -> sessionmaker[OrmSession]:
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(
            bind=get_engine(), expire_on_commit=False, autoflush=False, future=True
        )
    return _SessionFactory


@contextmanager
def session_scope() -> Iterator[OrmSession]:
    """Transactional unit-of-work. Commits on success, rolls back on exception."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
