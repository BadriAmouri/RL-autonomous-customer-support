"""Hybrid retriever: dense + BM25 → RRF fusion → cross-encoder rerank.

Pipeline per P26_RAG_Strategy.md §"Retrieval Pipeline":

    query
      ├─ dense retrieval  (Qdrant + gte-multilingual-base)  top-15
      └─ BM25 sparse retrieval                              top-15
           ↓
        RRF fusion                                          top-20
           ↓
        bge-reranker-v2-m3                                  top-3

Rules baked in:
  - Category filter is a `must` (runs inside HNSW, not post-filter).
  - Language filter is preferred; relaxed if no same-language hit clears
    the candidate pool.
  - BM25 failure is non-fatal — we fall back to dense-only and log it.
  - Reranker can be disabled via env (`RERANKER_ENABLED=false`).
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402
from src.embedder import embed_query  # noqa: E402
from src.vector_store import get_client  # noqa: E402

log = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    """One result row returned from the retriever."""

    id: str
    text: str
    score: float
    source_file: str
    category: str
    language: str
    heading: str
    title: str
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Stage 1 — dense
# ---------------------------------------------------------------------------
def _dense_search(
    query_vec: list[float],
    category: str,
    language: str | None,
    limit: int,
) -> list[RetrievedChunk]:
    from qdrant_client.http import models as qm

    must = [
        qm.FieldCondition(key="category", match=qm.MatchValue(value=category))
    ]
    if language:
        must.append(
            qm.FieldCondition(key="language", match=qm.MatchValue(value=language))
        )

    client = get_client()
    # qdrant-client >= 1.10 exposes `query_points`; older `search` was removed in 1.15.
    response = client.query_points(
        collection_name=settings.qdrant_collection,
        query=query_vec,
        query_filter=qm.Filter(must=must),
        limit=limit,
        with_payload=True,
    )
    return [_to_chunk(h.id, h.score, h.payload) for h in response.points]


def _to_chunk(point_id, score: float, payload: dict) -> RetrievedChunk:
    return RetrievedChunk(
        id=str(point_id),
        text=payload.get("text", ""),
        score=float(score),
        source_file=payload.get("source_file", ""),
        category=payload.get("category", ""),
        language=payload.get("language", ""),
        heading=payload.get("heading", ""),
        title=payload.get("title", ""),
        extra={
            "chunk_index": payload.get("chunk_index"),
            "ingested_at": payload.get("ingested_at"),
        },
    )


# ---------------------------------------------------------------------------
# Stage 2 — BM25
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def _tokenize(text: str) -> list[str]:
    """Cheap whitespace+word tokenizer. Handles Arabic and French via the
    `\\w` UNICODE class — good enough for keyword overlap; the cross-encoder
    does the real semantic matching downstream."""
    return [t.lower() for t in _TOKEN_RE.findall(text)]


def _bm25_search(
    query: str,
    category: str,
    language: str | None,
    limit: int,
) -> list[RetrievedChunk]:
    """Scroll all candidates in (category, language) from Qdrant and run BM25.

    Small KB so scrolling per query is fine; if the KB grows past ~10k chunks
    in a single category, swap to a precomputed BM25 index.
    """
    try:
        from rank_bm25 import BM25Okapi
    except ImportError as e:
        raise RuntimeError(
            "rank_bm25 is not installed. Run: pip install rank_bm25"
        ) from e
    from qdrant_client.http import models as qm

    must = [qm.FieldCondition(key="category", match=qm.MatchValue(value=category))]
    if language:
        must.append(
            qm.FieldCondition(key="language", match=qm.MatchValue(value=language))
        )

    client = get_client()
    points, _ = client.scroll(
        collection_name=settings.qdrant_collection,
        scroll_filter=qm.Filter(must=must),
        limit=10_000,
        with_payload=True,
    )
    if not points:
        return []

    corpus_tokens = [_tokenize(p.payload.get("text", "")) for p in points]
    bm25 = BM25Okapi(corpus_tokens)
    scores = bm25.get_scores(_tokenize(query))

    # Pair scores with points, take top-N.
    ranked = sorted(zip(points, scores), key=lambda x: x[1], reverse=True)[:limit]
    return [
        _to_chunk(p.id, float(score), p.payload)
        for p, score in ranked
        if score > 0  # discard non-matches
    ]


# ---------------------------------------------------------------------------
# Stage 3 — RRF fusion
# ---------------------------------------------------------------------------
def _rrf_fuse(
    ranked_lists: list[list[RetrievedChunk]],
    top_k: int,
    k_constant: int = 60,
) -> list[RetrievedChunk]:
    """Reciprocal Rank Fusion. `score(d) = sum_i 1 / (k + rank_i(d))`.

    Standard k = 60 (Cormack, Clarke, Buettcher, 2009).
    """
    fused: dict[str, tuple[RetrievedChunk, float]] = {}
    for lst in ranked_lists:
        for rank, chunk in enumerate(lst):
            contribution = 1.0 / (k_constant + rank + 1)
            if chunk.id in fused:
                _, prev = fused[chunk.id]
                fused[chunk.id] = (chunk, prev + contribution)
            else:
                fused[chunk.id] = (chunk, contribution)

    ordered = sorted(fused.values(), key=lambda x: x[1], reverse=True)
    out = []
    for chunk, fused_score in ordered[:top_k]:
        # Preserve the fused score on the returned object.
        chunk.score = fused_score
        out.append(chunk)
    return out


# ---------------------------------------------------------------------------
# Stage 4 — reranker
# ---------------------------------------------------------------------------
_reranker = None


def _get_reranker():
    global _reranker
    if _reranker is not None:
        return _reranker
    try:
        from sentence_transformers import CrossEncoder
    except ImportError as e:
        raise RuntimeError(
            "sentence-transformers is required for reranking. "
            "Run: pip install -r requirements.txt"
        ) from e
    log.info("Loading reranker: %s", settings.reranker_model)
    _reranker = CrossEncoder(settings.reranker_model)
    return _reranker


def _rerank(query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
    if not candidates:
        return []
    model = _get_reranker()
    pairs = [(query, c.text) for c in candidates]
    scores = model.predict(pairs)
    ranked = sorted(zip(candidates, scores), key=lambda x: float(x[1]), reverse=True)
    out = []
    for chunk, s in ranked:
        chunk.score = float(s)
        out.append(chunk)
    return out


# ---------------------------------------------------------------------------
# Public class
# ---------------------------------------------------------------------------
class HybridRetriever:
    """Dense + BM25 → RRF → reranker.

    Construct once per process (the reranker model is loaded lazily on first
    call). All knobs come from `settings`.
    """

    def retrieve(
        self,
        query: str,
        category: str,
        language: str | None = "en",
    ) -> list[RetrievedChunk]:
        if not query or not query.strip():
            raise ValueError("Cannot retrieve for an empty query.")

        # Stage 0 — embed once, reuse for dense + reranker pairs.
        query_vec = embed_query(query)

        # Stage 1 — dense
        dense = _dense_search(
            query_vec, category, language, limit=settings.dense_top_k
        )
        # Language relaxation: if nothing same-language, retry across all langs.
        if not dense and language is not None:
            log.info(
                "No same-language results for %r/%s; relaxing language filter.",
                category,
                language,
            )
            dense = _dense_search(
                query_vec, category, None, limit=settings.dense_top_k
            )

        # Stage 2 — BM25 (best-effort, Rule 4)
        try:
            bm25 = _bm25_search(query, category, language, limit=settings.bm25_top_k)
            if not bm25 and language is not None:
                bm25 = _bm25_search(query, category, None, limit=settings.bm25_top_k)
        except Exception as e:
            log.warning("BM25 failed (%s) — falling back to dense-only.", e)
            bm25 = []

        # Stage 3 — RRF
        fused = _rrf_fuse([dense, bm25], top_k=settings.rrf_top_k)

        # Stage 4 — rerank
        if not fused:
            return []
        if settings.reranker_enabled and len(fused) > settings.final_top_k:
            reranked = _rerank(query, fused)
            return reranked[: settings.final_top_k]
        return fused[: settings.final_top_k]


# Process-wide singleton — built lazily.
_retriever: HybridRetriever | None = None


def get_retriever() -> HybridRetriever:
    global _retriever
    if _retriever is None:
        _retriever = HybridRetriever()
    return _retriever
