"""Service health smoke tests — confirm postgres / redis / qdrant respond.

Marked integration. They don't fail when a service is offline — they skip with
an actionable message so `pytest -m integration` reports honestly which deps
are missing.
"""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.integration


def test_postgres_select_one(postgres_ready, db_session):
    from sqlalchemy import text

    assert postgres_ready
    assert db_session.execute(text("SELECT 1")).scalar() == 1


def test_redis_ping(redis_ready, settings):
    if not redis_ready:
        pytest.skip("Redis not reachable — run `docker compose up -d redis`.")
    import redis as redis_lib

    r = redis_lib.Redis.from_url(settings.redis_url)
    assert r.ping() is True


def test_qdrant_readyz(qdrant_ready, settings):
    if not qdrant_ready:
        pytest.skip("Qdrant not reachable — run `docker compose up -d qdrant`.")
    import httpx

    resp = httpx.get(f"{settings.qdrant_url}/readyz", timeout=3.0)
    assert resp.status_code == 200
