"""Embedder — wraps `gte-multilingual-base` for query and chunk embedding.

Same model is used for ingestion and retrieval (mandatory for a consistent
vector space — see P26_RAG_Strategy.md §"Stage 1 — Dense Retrieval").

The model is loaded lazily on first use so importing this module is cheap and
unit tests that don't touch embeddings stay fast.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402

log = logging.getLogger(__name__)


_embedder = None


def _load() -> "HuggingFaceEmbedding":  # type: ignore[name-defined]
    """Lazily construct the LlamaIndex HuggingFaceEmbedding wrapper."""
    global _embedder
    if _embedder is not None:
        return _embedder

    try:
        from llama_index.embeddings.huggingface import HuggingFaceEmbedding
    except ImportError as e:
        raise RuntimeError(
            "llama-index-embeddings-huggingface is not installed. "
            "Run: pip install -r requirements.txt"
        ) from e

    log.info("Loading embedding model: %s", settings.embedding_model)
    # `trust_remote_code=True` is required by the gte-multilingual family —
    # the model ships its own modeling code on the Hub.
    _embedder = HuggingFaceEmbedding(
        model_name=settings.embedding_model,
        trust_remote_code=True,
    )
    return _embedder


def get_embedder():
    """Return the singleton LlamaIndex embedding wrapper (loads on first call)."""
    return _load()


def embed_query(text: str) -> list[float]:
    """Embed a single query string → 768-d float vector."""
    if not text or not text.strip():
        raise ValueError("Cannot embed an empty query.")
    return _load().get_query_embedding(text)


def embed_batch(texts: Iterable[str]) -> list[list[float]]:
    """Embed many strings (documents/chunks). Returns one vector per input."""
    texts = list(texts)
    if not texts:
        return []
    return _load().get_text_embedding_batch(texts, show_progress=False)


if __name__ == "__main__":
    logging.basicConfig(level=settings.log_level)
    vec = embed_query("My LOS light is blinking red.")
    print(f"model = {settings.embedding_model}")
    print(f"dim   = {len(vec)}  (expected {settings.embedding_dim})")
    print(f"sample = [{vec[0]:.4f}, {vec[1]:.4f}, {vec[2]:.4f}, ...]")
    assert len(vec) == settings.embedding_dim, "embedding dim mismatch"
    print("OK")
