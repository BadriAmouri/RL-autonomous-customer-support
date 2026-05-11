"""Fast tests for the LLM adapter — exercises the factory + error paths
without making any live network calls."""

from __future__ import annotations

import pytest

from src.llm_adapter import (
    BaseLLMAdapter,
    LLMAdapterError,
    OllamaAdapter,
    OpenAIAdapter,
    get_adapter,
)


def test_base_is_abstract():
    with pytest.raises(NotImplementedError):
        BaseLLMAdapter().complete("sys", [{"role": "user", "content": "hi"}])


def test_openai_missing_key_raises(monkeypatch):
    # Force-clear the cached factory so the test exercises construction fresh.
    import src.llm_adapter as adapter_mod

    monkeypatch.setattr(adapter_mod, "_adapter_cache", None)
    monkeypatch.setattr(adapter_mod.settings, "llm_adapter", "openai")
    monkeypatch.setattr(adapter_mod.settings, "llm_api_key", "sk-replace-me")

    with pytest.raises(LLMAdapterError, match="LLM_API_KEY"):
        get_adapter()


def test_ollama_unreachable_raises(monkeypatch):
    import src.llm_adapter as adapter_mod

    monkeypatch.setattr(adapter_mod, "_adapter_cache", None)
    monkeypatch.setattr(adapter_mod.settings, "llm_adapter", "ollama")
    # Point at a definitely-closed port so the constructor's reachability
    # probe fails fast.
    monkeypatch.setattr(adapter_mod.settings, "ollama_base_url", "http://127.0.0.1:1")

    with pytest.raises(LLMAdapterError, match="Ollama is not reachable"):
        get_adapter()


def test_unknown_adapter_raises(monkeypatch):
    import src.llm_adapter as adapter_mod

    monkeypatch.setattr(adapter_mod, "_adapter_cache", None)
    monkeypatch.setattr(adapter_mod.settings, "llm_adapter", "claude-direct")

    with pytest.raises(LLMAdapterError, match="Unknown LLM_ADAPTER"):
        get_adapter()


@pytest.mark.slow
def test_openai_live_complete(monkeypatch):
    """Hits the configured endpoint. Skipped unless a real key is set."""
    import src.llm_adapter as adapter_mod

    if adapter_mod.settings.llm_api_key in ("", "sk-replace-me"):
        pytest.skip("No real LLM_API_KEY configured.")

    monkeypatch.setattr(adapter_mod, "_adapter_cache", None)
    monkeypatch.setattr(adapter_mod.settings, "llm_adapter", "openai")

    adapter = get_adapter()
    out = adapter.complete(
        system="Reply with exactly the word: PONG.",
        messages=[{"role": "user", "content": "ping"}],
    )
    assert isinstance(out, str) and len(out) > 0
