"""Hybrid retriever tests.

Fast tests cover the algorithmic pieces (RRF, tokenizer) with no services.
Slow+integration tests run the full pipeline against Qdrant and require
ingestion to have been performed beforehand.
"""

from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# Fast — algorithmic units
# ---------------------------------------------------------------------------
def test_tokenizer_handles_multilingual():
    from src.retriever import _tokenize

    en = _tokenize("My LOS light is blinking red.")
    fr = _tokenize("Le voyant LOS clignote en rouge.")
    ar = _tokenize("الإنترنت بطيء جداً")
    assert "los" in en
    assert "voyant" in fr
    assert all(len(t) > 0 for t in (en + fr + ar))


def test_rrf_fuse_prefers_consensus():
    """A chunk ranked highly by both lists should outscore chunks unique to one."""
    from src.retriever import RetrievedChunk, _rrf_fuse

    a = RetrievedChunk("a", "txt-a", 0.9, "f", "c", "en", "h", "t")
    b = RetrievedChunk("b", "txt-b", 0.5, "f", "c", "en", "h", "t")
    c = RetrievedChunk("c", "txt-c", 0.5, "f", "c", "en", "h", "t")

    # `a` is in both lists at rank 1; `b` and `c` are unique-to-one at rank 1.
    fused = _rrf_fuse([[a, b], [a, c]], top_k=3)
    assert fused[0].id == "a"
    assert {fused[1].id, fused[2].id} == {"b", "c"}


def test_rrf_handles_empty_lists():
    from src.retriever import RetrievedChunk, _rrf_fuse

    out = _rrf_fuse([[], []], top_k=5)
    assert out == []

    a = RetrievedChunk("a", "t", 0.0, "f", "c", "en", "h", "t")
    out = _rrf_fuse([[a], []], top_k=5)
    assert len(out) == 1 and out[0].id == "a"


def test_empty_query_rejected():
    from src.retriever import HybridRetriever

    with pytest.raises(ValueError):
        HybridRetriever().retrieve("   ", category="fiber_modem")


# ---------------------------------------------------------------------------
# Slow + integration — full pipeline against Qdrant
# Requires `python ingest.py` to have been run.
# ---------------------------------------------------------------------------
def _skip_unless_ready(qdrant_ready):
    if not qdrant_ready:
        pytest.skip("Qdrant not reachable.")


@pytest.mark.slow
@pytest.mark.integration
def test_retrieves_fiber_for_fiber_query(qdrant_ready):
    _skip_unless_ready(qdrant_ready)
    # Run ingestion first so the test is self-contained.
    from src.ingestor import run_ingestion
    from src.retriever import get_retriever

    run_ingestion()
    results = get_retriever().retrieve(
        "My LOS light is blinking red on the fiber modem.",
        category="fiber_modem",
    )
    assert len(results) > 0
    assert len(results) <= 3
    # Every returned chunk must respect the must-filter on category.
    assert all(r.category == "fiber_modem" for r in results)
    # The LOS light file should be the top hit (sanity, not strict).
    top_sources = {r.source_file for r in results}
    assert any("los_light" in s for s in top_sources)


@pytest.mark.slow
@pytest.mark.integration
def test_retrieves_wifi_for_wifi_query(qdrant_ready):
    _skip_unless_ready(qdrant_ready)
    from src.ingestor import run_ingestion
    from src.retriever import get_retriever

    run_ingestion()
    results = get_retriever().retrieve(
        "My WiFi doesn't reach the bedroom — what can I do?",
        category="wifi_connectivity",
    )
    assert results
    assert all(r.category == "wifi_connectivity" for r in results)


@pytest.mark.slow
@pytest.mark.integration
def test_category_filter_isolates(qdrant_ready):
    """A fiber query filtered to wifi must NOT return fiber chunks."""
    _skip_unless_ready(qdrant_ready)
    from src.ingestor import run_ingestion
    from src.retriever import get_retriever

    run_ingestion()
    results = get_retriever().retrieve(
        "LOS light blinking red", category="wifi_connectivity"
    )
    # Either no results, or all are wifi_connectivity — never fiber.
    assert all(r.category == "wifi_connectivity" for r in results)
