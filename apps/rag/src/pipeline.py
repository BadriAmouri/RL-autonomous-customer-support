"""End-to-end query pipeline — one call per turn.

Mirrors the 10-step trace in P26_RAG_Strategy.md §"Abstract Pipeline":

  1. fetch session history + summary (Redis → Postgres fallback)
  2. detect language
  3. classify category (Phase 1: trivial — caller passes it, or heuristic)
  4. embed query
  5. dense retrieve + BM25 → RRF → rerank → top-3 chunks
  6. assemble prompt (system + chunks + summary + last N turns + new query)
  7. call LLM
  8. write user turn + assistant turn to Postgres FIRST, then Redis
  9. if history > K, summarise the oldest 5 turns (LLM call), persist summary
 10. return PipelineResult — caller handles feedback (L4) afterwards
"""

from __future__ import annotations

import logging
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402
from src.llm_adapter import LLMAdapterError, get_adapter  # noqa: E402
from src.retriever import RetrievedChunk, get_retriever  # noqa: E402
from src.session_store import SessionStore, get_session_store  # noqa: E402

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------
@dataclass
class PipelineResult:
    session_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    response: str
    language: str
    category: str
    chunks: list[RetrievedChunk]
    summary_triggered: bool
    latency_ms: int
    error: str | None = None
    extras: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Language detection — cheap heuristic, replaced by a real classifier in L1
# ---------------------------------------------------------------------------
_AR_RE = re.compile(r"[؀-ۿݐ-ݿ]")
_FR_HINTS = re.compile(
    r"[àâçéèêëîïôûùüÿœæ]|"
    r"\b(le|la|les|de|du|des|une?|et|est|pas|que|qui|mon|ma|mes|"
    r"ce|cette|ces|à|où|pourquoi|comment|votre|notre)\b",
    re.IGNORECASE,
)


def detect_language(text: str) -> str:
    """Return 'ar', 'fr', or 'en'. Defaults to 'en' if uncertain."""
    if _AR_RE.search(text):
        return "ar"
    if _FR_HINTS.search(text):
        return "fr"
    return "en"


# ---------------------------------------------------------------------------
# Category classification — placeholder until L1 exists
# ---------------------------------------------------------------------------
_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "fiber_modem",
        ("los", "ont", "modem", "fibre", "fiber", "fibra", "voyant", "ضوء", "ليف"),
    ),
    (
        "wifi_connectivity",
        ("wifi", "wi-fi", "ssid", "2.4", "5ghz", "5 ghz", "antenne", "router range", "واي", "شبكة لاسلكية"),
    ),
    (
        "internet_speed",
        ("slow", "speed", "lent", "lente", "vitesse", "débit", "upload", "download",
         "ping", "بطيء", "سرعة"),
    ),
    (
        "network_config",
        ("dns", "wpa", "password", "mot de passe", "كلمة سر", "ip address",
         "192.168", "router admin", "paramètres"),
    ),
    (
        "device_issues",
        ("laptop", "phone", "iphone", "android", "tablet", "tablette", "ps5",
         "console", "ordinateur", "هاتف"),
    ),
    (
        "billing_account",
        ("bill", "billing", "facture", "facturation", "charge", "subscription",
         "abonnement", "فاتورة", "حساب"),
    ),
]


def classify_category(text: str) -> str:
    """Pick the most-mentioned category. Defaults to fiber_modem (most common
    real-world ticket on AT). Replaced by the L1 classifier in Phase 2."""
    text_lc = text.lower()
    scores: dict[str, int] = {}
    for cat, kws in _CATEGORY_KEYWORDS:
        scores[cat] = sum(1 for kw in kws if kw in text_lc)
    best = max(scores.items(), key=lambda x: x[1])
    return best[0] if best[1] > 0 else "fiber_modem"


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------
_LANG_NAME = {"en": "English", "fr": "French", "ar": "Modern Standard Arabic"}


def _build_system_prompt(language: str) -> str:
    lang = _LANG_NAME.get(language, "English")
    return (
        f"You are a telecom customer-support agent for Algeria Telecom broadband.\n"
        f"Answer ONLY using the provided context passages. If the answer is not in "
        f"the context, say you don't know and suggest the customer contact support.\n"
        f"Be concise: 2–4 sentences plus, if useful, a short numbered list.\n"
        f"Respond in {lang}. Do not invent product names, prices, or phone numbers."
    )


def _format_context(chunks: list[RetrievedChunk]) -> str:
    if not chunks:
        return "(no context passages were retrieved)"
    blocks = []
    for i, c in enumerate(chunks, start=1):
        blocks.append(
            f"[Chunk {i}] ({c.source_file} — {c.heading})\n{c.text.strip()}"
        )
    return "\n\n".join(blocks)


def _build_user_payload(
    query: str, chunks: list[RetrievedChunk], summary: str | None, history: list[dict]
) -> list[dict]:
    """Build the `messages` list passed to the LLM adapter.

    Format: optional summary as a context preface, then prior turns, then the
    new user question. The system prompt is sent separately by the adapter.
    """
    messages: list[dict] = []

    preamble = f"Context passages (top-{len(chunks)}):\n{_format_context(chunks)}"
    if summary:
        preamble += f"\n\nEarlier conversation summary:\n{summary}"
    messages.append({"role": "user", "content": preamble})
    messages.append(
        {
            "role": "assistant",
            "content": "Understood. I will answer only from the provided context.",
        }
    )

    # Up to the last K-1 turns so we leave room for the new user message.
    keep = settings.history_k_turns - 1
    for turn in history[-keep:]:
        messages.append({"role": turn["role"], "content": turn["content"]})

    messages.append({"role": "user", "content": query})
    return messages


# ---------------------------------------------------------------------------
# Summarisation (L5 trigger)
# ---------------------------------------------------------------------------
def _summarise_old_turns(turns: list[dict]) -> str:
    """Ask the LLM to compress a slice of old turns into ~2 sentences."""
    conversation = "\n".join(f"{t['role'].upper()}: {t['content']}" for t in turns)
    system = (
        "You compress customer-support conversations. "
        "Reply with exactly 2 short sentences, in English, preserving the issue "
        "and any resolution status. No preamble. No bullet points."
    )
    return get_adapter().complete(
        system=system,
        messages=[{"role": "user", "content": conversation}],
    )


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------
class Pipeline:
    def __init__(self, store: SessionStore | None = None) -> None:
        self.store = store or get_session_store()
        self.retriever = get_retriever()

    def run(
        self,
        query: str,
        session_id: uuid.UUID | str | None = None,
        category_override: str | None = None,
        language_override: str | None = None,
    ) -> PipelineResult:
        t0 = time.perf_counter()

        if not query or not query.strip():
            raise ValueError("Empty query.")

        # 1+2+3. Language + category — overrides win for testability.
        language = language_override or detect_language(query)
        category = category_override or classify_category(query)

        # Ensure the session exists (creates if missing).
        sid = self.store.get_or_create_session(
            session_id, language=language, category=category
        )

        # Read history + summary (Redis → Postgres fallback inside the store).
        history = self.store.get_history(sid)
        summary = self.store.get_summary(sid)

        # 4+5. Retrieve.
        chunks = self.retriever.retrieve(query, category=category, language=language)

        # 6+7. Build prompt, call the LLM.
        messages = _build_user_payload(query, chunks, summary, history)
        try:
            response = get_adapter().complete(
                system=_build_system_prompt(language), messages=messages
            )
        except LLMAdapterError as e:
            # Surface a usable result so the caller can show an error to the
            # user and still log the user's question for diagnostics.
            log.error("LLM call failed: %s", e)
            user_mid = self.store.append_message(
                sid, "user", query, layer_path="L3", chunks_used=None
            )
            return PipelineResult(
                session_id=sid,
                user_message_id=user_mid,
                assistant_message_id=user_mid,  # no assistant turn produced
                response="",
                language=language,
                category=category,
                chunks=chunks,
                summary_triggered=False,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                error=str(e),
            )

        # 8. Persist both turns (Postgres first, Redis cached inside the store).
        chunk_refs = [
            {
                "source_file": c.source_file,
                "heading": c.heading,
                "score": c.score,
                "chunk_index": c.extra.get("chunk_index"),
            }
            for c in chunks
        ]
        user_mid = self.store.append_message(
            sid, "user", query, layer_path="L3", chunks_used=chunk_refs
        )
        asst_mid = self.store.append_message(
            sid, "assistant", response, layer_path="L3", chunks_used=chunk_refs
        )

        # 9. Summarisation trigger (L5).
        summary_triggered = False
        # Two messages were just added; re-read history length from the store.
        new_history = self.store.get_history(sid, k=settings.history_k_turns + 10)
        if len(new_history) > settings.history_k_turns:
            try:
                oldest = new_history[: max(5, settings.history_k_turns // 2)]
                new_summary = _summarise_old_turns(oldest)
                # Compose with any prior summary so context is not lost.
                merged = (summary + " " + new_summary).strip() if summary else new_summary
                self.store.set_summary(sid, merged)
                summary_triggered = True
            except LLMAdapterError as e:
                log.warning("Summarisation failed (non-fatal): %s", e)

        return PipelineResult(
            session_id=sid,
            user_message_id=user_mid,
            assistant_message_id=asst_mid,
            response=response,
            language=language,
            category=category,
            chunks=chunks,
            summary_triggered=summary_triggered,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )


_pipeline: Pipeline | None = None


def get_pipeline() -> Pipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = Pipeline()
    return _pipeline
