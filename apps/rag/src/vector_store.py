"""Qdrant vector store wrapper.

Centralises three things:
  - the singleton QdrantClient (one TCP/HTTP pool per process),
  - `ensure_collection()` — idempotent create-if-missing,
  - `get_qdrant_index()` — a LlamaIndex VectorStoreIndex bound to the collection,
    used by both the ingestor and the retriever so they share one source of truth.

Per the implementation prompt's "QUESTIONS TO ASK IF AMBIGUOUS":
  - Qdrant unreachable at startup → fail fast with a clear error message.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402

log = logging.getLogger(__name__)


_client = None
_index = None


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
def get_client():
    """Process-wide QdrantClient. Verifies the server responds on construction."""
    global _client
    if _client is not None:
        return _client

    try:
        from qdrant_client import QdrantClient
    except ImportError as e:
        raise RuntimeError(
            "qdrant-client is not installed. Run: pip install -r requirements.txt"
        ) from e

    log.info("Connecting to Qdrant at %s", settings.qdrant_url)
    try:
        client = QdrantClient(url=settings.qdrant_url, timeout=30.0)
        # Force a network round-trip so unreachable Qdrant fails here, not later.
        client.get_collections()
    except Exception as e:
        raise RuntimeError(
            f"Qdrant is not reachable at {settings.qdrant_url}. "
            f"Run `docker compose up -d qdrant`. Underlying error: {e}"
        ) from e

    _client = client
    return _client


# ---------------------------------------------------------------------------
# Collection management
# ---------------------------------------------------------------------------
def ensure_collection(
    name: str | None = None, vector_size: int | None = None
) -> str:
    """Create the collection if it doesn't exist. Idempotent.

    Returns the collection name. Safe to call repeatedly: an existing collection
    with the same name is a no-op (we don't recreate or wipe).
    """
    from qdrant_client.http import models as qm

    client = get_client()
    collection = name or settings.qdrant_collection
    size = vector_size or settings.embedding_dim

    existing = {c.name for c in client.get_collections().collections}
    if collection in existing:
        log.info("Qdrant collection %r already exists — leaving it alone.", collection)
        return collection

    log.info("Creating Qdrant collection %r (dim=%d, cosine).", collection, size)
    client.create_collection(
        collection_name=collection,
        vectors_config=qm.VectorParams(size=size, distance=qm.Distance.COSINE),
    )

    # Payload indexes for the two filters used at query time. Keyword index on
    # `category` is mandatory for must-filter to use the index path inside HNSW.
    for field, schema in (
        ("category", qm.PayloadSchemaType.KEYWORD),
        ("language", qm.PayloadSchemaType.KEYWORD),
    ):
        try:
            client.create_payload_index(
                collection_name=collection, field_name=field, field_schema=schema
            )
        except Exception as e:  # already exists or transient — non-fatal
            log.debug("Payload index %s already present or skipped: %s", field, e)

    return collection


def collection_count(name: str | None = None) -> int:
    """Return the number of points currently stored in the collection."""
    client = get_client()
    collection = name or settings.qdrant_collection
    info = client.get_collection(collection_name=collection)
    return int(info.points_count or 0)


# ---------------------------------------------------------------------------
# LlamaIndex bridge
# ---------------------------------------------------------------------------
def get_qdrant_index():
    """Return a LlamaIndex `VectorStoreIndex` bound to our collection.

    The ingestor and the retriever both build on top of this so they share the
    exact same vector space and metadata schema.
    """
    global _index
    if _index is not None:
        return _index

    try:
        from llama_index.core import StorageContext, VectorStoreIndex
        from llama_index.vector_stores.qdrant import QdrantVectorStore
    except ImportError as e:
        raise RuntimeError(
            "llama-index-vector-stores-qdrant is not installed. "
            "Run: pip install -r requirements.txt"
        ) from e

    from src.embedder import get_embedder

    ensure_collection()
    vector_store = QdrantVectorStore(
        client=get_client(),
        collection_name=settings.qdrant_collection,
    )
    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    _index = VectorStoreIndex.from_vector_store(
        vector_store=vector_store,
        storage_context=storage_context,
        embed_model=get_embedder(),
    )
    return _index


if __name__ == "__main__":
    logging.basicConfig(level=settings.log_level)
    name = ensure_collection()
    print(f"collection = {name}")
    print(f"count      = {collection_count(name)}")
    # Idempotency: a second call should not error.
    ensure_collection()
    print("ensure_collection() is idempotent — OK")
