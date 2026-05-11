"""Fast unit tests for the Settings class."""

from __future__ import annotations

from pathlib import Path


def test_settings_load(settings):
    assert settings.embedding_dim == 768
    assert settings.qdrant_collection
    assert settings.llm_adapter in ("openai", "ollama")


def test_chunk_params_sane(settings):
    assert settings.chunk_size > settings.chunk_overlap > 0


def test_topk_pipeline_widens_then_narrows(settings):
    # Retrieval funnel: each fan-in stage >= the final cut.
    assert settings.dense_top_k >= settings.final_top_k
    assert settings.bm25_top_k >= settings.final_top_k
    assert settings.rrf_top_k >= settings.final_top_k


def test_paths_resolve_inside_rag_root(settings):
    # Both derived paths must live under apps/rag/ on a fresh clone.
    rag_root = Path(__file__).resolve().parents[1]
    assert str(settings.kb_path).startswith(str(rag_root))
    assert str(settings.reward_log_full_path).startswith(str(rag_root))


def test_log_level_uppercased(settings):
    # The validator should normalise to upper-case.
    assert settings.log_level == settings.log_level.upper()


def test_database_url_uses_psycopg(settings):
    # SQLAlchemy 2.x with psycopg 3 requires the +psycopg dialect, not +psycopg2.
    assert "+psycopg" in settings.database_url
