"""Embedder tests — heavy because they load the gte-multilingual-base model.
All marked `slow` so they only run when explicitly requested."""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.slow


def test_query_dim_matches_settings(settings):
    from src.embedder import embed_query

    vec = embed_query("My LOS light is blinking red.")
    assert isinstance(vec, list)
    assert len(vec) == settings.embedding_dim
    assert all(isinstance(x, float) for x in vec[:5])


def test_batch_returns_one_vector_per_text(settings):
    from src.embedder import embed_batch

    texts = [
        "My LOS light is blinking red.",
        "Mon WiFi ne fonctionne pas.",
        "الإنترنت بطيء جداً",
    ]
    vecs = embed_batch(texts)
    assert len(vecs) == len(texts)
    for v in vecs:
        assert len(v) == settings.embedding_dim


def test_empty_query_raises():
    from src.embedder import embed_query

    with pytest.raises(ValueError):
        embed_query("   ")


def test_same_text_yields_same_vector():
    from src.embedder import embed_query

    a = embed_query("How do I reset my router?")
    b = embed_query("How do I reset my router?")
    assert a == b
