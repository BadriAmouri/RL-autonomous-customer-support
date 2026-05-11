"""Pipeline orchestrator tests."""

from __future__ import annotations

import uuid

import pytest


# ---------------------------------------------------------------------------
# Fast unit pieces — heuristics + prompt assembly
# ---------------------------------------------------------------------------
def test_language_detection():
    from src.pipeline import detect_language

    assert detect_language("My LOS light is blinking.") == "en"
    assert detect_language("Le voyant LOS clignote en rouge.") == "fr"
    assert detect_language("الإنترنت بطيء جداً") == "ar"


def test_category_classification_picks_dominant_keyword():
    from src.pipeline import classify_category

    assert classify_category("My LOS light is red on the modem") == "fiber_modem"
    assert classify_category("Why is my upload speed so slow?") == "internet_speed"
    assert (
        classify_category("How do I change my Wi-Fi password and DNS?")
        == "network_config"
    )
    assert classify_category("WiFi doesn't reach the bedroom") == "wifi_connectivity"


def test_category_falls_back_to_fiber_modem_when_unknown():
    from src.pipeline import classify_category

    # No keyword hits — the strategy doc's most-common category wins.
    assert classify_category("hello there") == "fiber_modem"


def test_build_user_payload_includes_context_and_history():
    from src.pipeline import _build_user_payload
    from src.retriever import RetrievedChunk

    chunks = [
        RetrievedChunk(
            "id1",
            "Fiber LOS body text.",
            0.9,
            "fiber_modem/los_light.md",
            "fiber_modem",
            "en",
            "LOS Light",
            "LOS",
        )
    ]
    msgs = _build_user_payload(
        "Why is LOS red?",
        chunks=chunks,
        summary=None,
        history=[
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello!"},
        ],
    )
    # First message must contain the context block.
    assert "Fiber LOS body text" in msgs[0]["content"]
    # Last message is the new user question.
    assert msgs[-1] == {"role": "user", "content": "Why is LOS red?"}
    # History was preserved between the priming pair and the final question.
    roles = [m["role"] for m in msgs]
    assert "assistant" in roles  # at least the priming + any historical asst


def test_build_user_payload_with_summary():
    from src.pipeline import _build_user_payload

    msgs = _build_user_payload(
        "follow-up",
        chunks=[],
        summary="Earlier the user asked about WiFi range; advised mesh.",
        history=[],
    )
    assert "Earlier conversation summary" in msgs[0]["content"]
    assert "mesh" in msgs[0]["content"]


# ---------------------------------------------------------------------------
# Slow + integration — full pipeline; requires LLM key, services, ingestion.
# ---------------------------------------------------------------------------
@pytest.mark.slow
@pytest.mark.integration
def test_pipeline_end_to_end(qdrant_ready, postgres_ready, settings):
    if not (qdrant_ready and postgres_ready):
        pytest.skip("Services not reachable.")
    if settings.llm_api_key in ("", "sk-replace-me") and settings.llm_adapter == "openai":
        pytest.skip("No real LLM_API_KEY configured for the openai adapter.")

    from src.ingestor import run_ingestion
    from src.pipeline import get_pipeline
    from src.db.connection import session_scope
    from src.db.models import Feedback, Message, Session as DBSession

    run_ingestion()  # ensure KB is present

    pipe = get_pipeline()
    result = pipe.run("My LOS light is blinking red on the fiber modem.")

    try:
        assert result.response, "LLM returned an empty response"
        assert result.category == "fiber_modem"
        assert result.language == "en"
        assert len(result.chunks) > 0
        assert result.latency_ms > 0

        # Two new rows in Postgres for this turn.
        with session_scope() as db:
            rows = (
                db.query(Message)
                .filter_by(session_id=result.session_id)
                .order_by(Message.timestamp)
                .all()
            )
            assert len(rows) == 2
            assert rows[0].role == "user"
            assert rows[1].role == "assistant"
            assert rows[1].chunks_used  # JSONB column populated
    finally:
        # Clean up the test session.
        with session_scope() as db:
            db.query(Feedback).filter_by(session_id=result.session_id).delete()
            db.query(Message).filter_by(session_id=result.session_id).delete()
            db.query(DBSession).filter_by(id=result.session_id).delete()
