"""Qdrant wrapper — needs a running qdrant container."""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.integration


def _skip_if_no_qdrant(qdrant_ready):
    if not qdrant_ready:
        pytest.skip("Qdrant not reachable — run `docker compose up -d qdrant`.")


def test_client_connects(qdrant_ready):
    _skip_if_no_qdrant(qdrant_ready)
    from src.vector_store import get_client

    client = get_client()
    assert client.get_collections() is not None


def test_ensure_collection_creates_and_is_idempotent(qdrant_ready, settings):
    _skip_if_no_qdrant(qdrant_ready)
    from src.vector_store import collection_count, ensure_collection, get_client

    name = ensure_collection()
    assert name == settings.qdrant_collection

    # Second call must not raise and must not change the count.
    before = collection_count(name)
    ensure_collection()
    after = collection_count(name)
    assert before == after

    # Verify vector config matches our embedding dim.
    info = get_client().get_collection(collection_name=name)
    cfg = info.config.params.vectors
    # qdrant-client returns either a VectorParams or a dict depending on version
    dim = getattr(cfg, "size", None) or cfg["size"]  # type: ignore[index]
    assert dim == settings.embedding_dim


def test_payload_indexes_present(qdrant_ready, settings):
    _skip_if_no_qdrant(qdrant_ready)
    from src.vector_store import ensure_collection, get_client

    name = ensure_collection()
    info = get_client().get_collection(collection_name=name)
    payload_schema = info.payload_schema or {}
    # Must-filter on category needs a keyword index inside the HNSW path.
    assert "category" in payload_schema
    assert "language" in payload_schema
