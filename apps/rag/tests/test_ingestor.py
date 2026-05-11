"""Ingestor — frontmatter parsing is fast; the full pipeline is slow."""

from __future__ import annotations

import pytest


def test_frontmatter_parsing_extracts_category(settings):
    from src.ingestor import _parse_frontmatter

    sample_path = next(settings.kb_path.rglob("los_light.md"))
    meta = _parse_frontmatter(sample_path.read_text(encoding="utf-8"), sample_path)
    assert meta["category"] == "fiber_modem"
    assert "en" in meta["languages_declared"]
    assert meta["title"]


def test_missing_category_is_rejected(tmp_path):
    """The prompt says: refuse to silently default a missing category."""
    from src.ingestor import _parse_frontmatter

    bad = tmp_path / "bad.md"
    bad.write_text("## Title\n\nSome body text without a category line.\n")
    with pytest.raises(ValueError, match="missing '\\*\\*Category"):
        _parse_frontmatter(bad.read_text(), bad)


def test_load_documents_walks_kb(settings):
    from src.ingestor import load_documents

    docs = load_documents()
    assert len(docs) >= 10
    cats = {d["frontmatter"]["category"] for d in docs}
    assert len(cats) >= 5


# ---------------------------------------------------------------------------
# Full pipeline — slow because it loads the embedder and round-trips to Qdrant.
# ---------------------------------------------------------------------------
@pytest.mark.slow
@pytest.mark.integration
def test_run_ingestion_is_idempotent(qdrant_ready, settings):
    if not qdrant_ready:
        pytest.skip("Qdrant not reachable — run `docker compose up -d qdrant`.")

    from src.ingestor import run_ingestion
    from src.vector_store import collection_count

    first = run_ingestion()
    assert first["chunks"] > 0
    count_after_first = collection_count()

    # Run again — same KB, same point IDs → no growth, no duplicates.
    second = run_ingestion()
    count_after_second = collection_count()

    assert count_after_second == count_after_first, (
        f"Idempotency broken: {count_after_first} → {count_after_second}"
    )
    assert second["chunks"] == first["chunks"]


@pytest.mark.slow
@pytest.mark.integration
def test_payload_carries_category_and_language(qdrant_ready, settings):
    if not qdrant_ready:
        pytest.skip("Qdrant not reachable.")
    from src.ingestor import run_ingestion
    from src.vector_store import get_client

    run_ingestion()

    client = get_client()
    points, _ = client.scroll(
        collection_name=settings.qdrant_collection, limit=5, with_payload=True
    )
    assert points, "scroll returned no points"
    for p in points:
        assert "category" in p.payload
        assert "language" in p.payload
        assert "text" in p.payload
        assert "source_file" in p.payload
