"""LLM model adapter — the only file that changes between Phase 1 and Phase 3.

Phase 1: LLM_ADAPTER=openai  → any OpenAI-compatible endpoint.
Phase 3: LLM_ADAPTER=ollama  → local Ollama at localhost:11434.

Both implementations share the same `complete(system, messages) -> str`
contract so every caller (response generation, summarisation) is unaware of
which provider is wired in.

Per the implementation prompt's "QUESTIONS TO ASK IF AMBIGUOUS":
  - empty LLM responses are surfaced as exceptions, never silently returned;
  - unreachable endpoints raise a clear, human-readable RuntimeError instead
    of a raw Python traceback.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import httpx

# Allow `from config import settings` regardless of where this is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402

log = logging.getLogger(__name__)

Message = dict[str, str]  # {"role": "user"|"assistant"|"system", "content": "..."}


class LLMAdapterError(RuntimeError):
    """Raised when the LLM provider is unreachable or returns an empty response."""


class BaseLLMAdapter:
    """Subclasses implement `complete`. Nothing else."""

    name: str = "base"

    def complete(self, system: str, messages: list[Message]) -> str:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# OpenAI-compatible (Phase 1)
# ---------------------------------------------------------------------------
class OpenAIAdapter(BaseLLMAdapter):
    """Hits any OpenAI-compatible /chat/completions endpoint."""

    name = "openai"

    def __init__(self) -> None:
        # Lazy-imported so the dep is optional until this adapter is selected.
        try:
            from openai import OpenAI
        except ImportError as e:
            raise LLMAdapterError(
                "The `openai` package is not installed. Run: pip install openai"
            ) from e

        if not settings.llm_api_key or settings.llm_api_key == "sk-replace-me":
            raise LLMAdapterError(
                "LLM_API_KEY is not set. Edit .env and provide a real key for "
                "the OpenAI-compatible endpoint, or set LLM_ADAPTER=ollama."
            )

        self._client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_api_base,
            timeout=60.0,
        )
        self._model = settings.llm_model

    def complete(self, system: str, messages: list[Message]) -> str:
        payload = [{"role": "system", "content": system}, *messages]
        try:
            resp = self._client.chat.completions.create(
                model=self._model,
                messages=payload,  # type: ignore[arg-type]
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens,
            )
        except Exception as e:
            raise LLMAdapterError(
                f"OpenAI adapter call failed ({type(e).__name__}): {e}"
            ) from e

        if not resp.choices or not resp.choices[0].message.content:
            raise LLMAdapterError("LLM returned an empty response.")
        return resp.choices[0].message.content.strip()


# ---------------------------------------------------------------------------
# Ollama (Phase 3)
# ---------------------------------------------------------------------------
class OllamaAdapter(BaseLLMAdapter):
    """Hits a local Ollama server at OLLAMA_BASE_URL."""

    name = "ollama"

    def __init__(self) -> None:
        self._base = settings.ollama_base_url.rstrip("/")
        self._model = settings.ollama_model
        # Fail fast with a friendly message if Ollama is unreachable.
        try:
            r = httpx.get(f"{self._base}/api/tags", timeout=3.0)
            r.raise_for_status()
        except Exception as e:
            raise LLMAdapterError(
                f"Ollama is not reachable at {self._base}. "
                f"Start it (`ollama serve`) and ensure model '{self._model}' "
                f"is pulled (`ollama pull {self._model}`). Underlying error: {e}"
            ) from e

    def complete(self, system: str, messages: list[Message]) -> str:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "options": {
                "temperature": settings.llm_temperature,
                "num_predict": settings.llm_max_tokens,
            },
        }
        try:
            r = httpx.post(f"{self._base}/api/chat", json=body, timeout=120.0)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            raise LLMAdapterError(
                f"Ollama adapter call failed ({type(e).__name__}): {e}"
            ) from e

        content = (data.get("message") or {}).get("content", "").strip()
        if not content:
            raise LLMAdapterError("Ollama returned an empty response.")
        return content


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------
_adapter_cache: BaseLLMAdapter | None = None


def get_adapter() -> BaseLLMAdapter:
    """Return the configured adapter (cached for the process lifetime)."""
    global _adapter_cache
    if _adapter_cache is not None:
        return _adapter_cache

    choice = settings.llm_adapter.lower()
    log.info("Initialising LLM adapter: %s", choice)
    if choice == "openai":
        _adapter_cache = OpenAIAdapter()
    elif choice == "ollama":
        _adapter_cache = OllamaAdapter()
    else:
        raise LLMAdapterError(
            f"Unknown LLM_ADAPTER={choice!r}. Valid values: 'openai', 'ollama'."
        )
    return _adapter_cache


if __name__ == "__main__":
    logging.basicConfig(level=settings.log_level)
    try:
        adapter = get_adapter()
        out = adapter.complete(
            system="You are a terse assistant. Reply in one short sentence.",
            messages=[{"role": "user", "content": "Say hello in exactly 5 words."}],
        )
        print(f"[{adapter.name}] {out}")
    except LLMAdapterError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
