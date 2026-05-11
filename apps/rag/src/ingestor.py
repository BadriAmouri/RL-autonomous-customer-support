"""KB ingestion: Markdown → chunks → embeddings → Qdrant upsert.

Idempotent by design (Rule 5 in the implementation prompt): each chunk gets a
deterministic UUID derived from `(source_file, chunk_index, content_sha)`, so
running `ingest.py` twice on an unchanged KB produces exactly the same set of
points in Qdrant — no duplicates, no growth.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings  # noqa: E402
from src.embedder import embed_batch, get_embedder  # noqa: E402
from src.vector_store import (  # noqa: E402
    collection_count,
    ensure_collection,
    get_client,
)

log = logging.getLogger(__name__)


# Stable namespace so the deterministic UUIDs are reproducible across runs and
# machines. (Generated once, then frozen.)
_INGEST_NAMESPACE = uuid.UUID("4f5a8b6e-3c7d-4d9b-8a1c-7e5f0b9d2a3c")

_CATEGORY_RE = re.compile(r"^\*\*Category:\*\*\s*(\S+)\s*$", re.MULTILINE)
_LANGUAGES_RE = re.compile(r"^\*\*Languages:\*\*\s*([^\n]+)$", re.MULTILINE)
_TITLE_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


# ---------------------------------------------------------------------------
# Frontmatter parsing
# ---------------------------------------------------------------------------
def _parse_frontmatter(text: str, source: Path) -> dict:
    """Extract title, category, and languages from a KB markdown file."""
    m_title = _TITLE_RE.search(text)
    m_cat = _CATEGORY_RE.search(text)
    m_lang = _LANGUAGES_RE.search(text)

    if not m_cat:
        raise ValueError(
            f"{source}: missing '**Category:** ...' line. "
            "Cannot ingest without an explicit category — refusing to guess."
        )
    if not m_title:
        raise ValueError(f"{source}: missing top-level '## Title' heading.")

    languages = (
        [s.strip() for s in m_lang.group(1).split(",") if s.strip()]
        if m_lang
        else ["en"]
    )

    return {
        "title": m_title.group(1).strip(),
        "category": m_cat.group(1).strip(),
        # The default language for ingestion — the body text. KB docs are
        # English in this phase; the `gte-multilingual-base` model handles
        # cross-lingual retrieval against FR/AR queries.
        "language": "en",
        "languages_declared": languages,
    }


# ---------------------------------------------------------------------------
# Loading + chunking
# ---------------------------------------------------------------------------
def load_documents(kb_dir: Path | None = None) -> list[dict]:
    """Return a list of `{path, frontmatter, text}` dicts for every .md file."""
    root = kb_dir or settings.kb_path
    if not root.exists():
        raise FileNotFoundError(f"KB directory not found: {root}")

    docs = []
    for f in sorted(root.rglob("*.md")):
        text = f.read_text(encoding="utf-8")
        meta = _parse_frontmatter(text, f)
        # Parent directory must match the declared category (caught by the
        # KB structural test — but ingestion guards too).
        if f.parent.name != meta["category"]:
            raise ValueError(
                f"{f}: declared category {meta['category']!r} does not match "
                f"directory {f.parent.name!r}."
            )
        docs.append({"path": f, "frontmatter": meta, "text": text})
    log.info("Loaded %d KB documents from %s", len(docs), root)
    return docs


def chunk_documents(docs: Iterable[dict]) -> list[dict]:
    """Split documents on Markdown headings. Returns a flat list of chunk dicts.

    Per P26_RAG_Strategy.md §"Chunking Strategy", structured KB docs use
    `MarkdownNodeParser`; plain text falls back to `SentenceSplitter` —
    but every KB file in this project is structured Markdown.
    """
    from llama_index.core import Document
    from llama_index.core.node_parser import MarkdownNodeParser

    parser = MarkdownNodeParser()
    chunks: list[dict] = []

    for d in docs:
        meta = d["frontmatter"]
        rel_source = d["path"].relative_to(settings.kb_path).as_posix()
        # One LlamaIndex Document per source file with metadata that will be
        # inherited by every chunk produced from it.
        doc = Document(
            text=d["text"],
            metadata={
                "source_file": rel_source,
                "category": meta["category"],
                "language": meta["language"],
                "title": meta["title"],
            },
        )
        nodes = parser.get_nodes_from_documents([doc])
        for idx, n in enumerate(nodes):
            # The MarkdownNodeParser stores section headings under
            # `header_path` (newer LI) or `Header_n` keys (older LI). We pick
            # the most-specific one available.
            heading = (
                n.metadata.get("header_path")
                or n.metadata.get("Header_3")
                or n.metadata.get("Header_2")
                or meta["title"]
            )
            chunks.append(
                {
                    "text": n.get_content(),
                    "source_file": rel_source,
                    "category": meta["category"],
                    "language": meta["language"],
                    "title": meta["title"],
                    "heading": heading,
                    "chunk_index": idx,
                }
            )

    log.info("Produced %d chunks from %d documents", len(chunks), len(list(docs)))
    return chunks


# ---------------------------------------------------------------------------
# Upsert
# ---------------------------------------------------------------------------
def _point_id_for(source_file: str, chunk_index: int, text: str) -> str:
    """Deterministic UUIDv5 — same input ⇒ same point id ⇒ upsert, not insert."""
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    key = f"{source_file}::{chunk_index}::{sha}"
    return str(uuid.uuid5(_INGEST_NAMESPACE, key))


def upsert_to_qdrant(chunks: list[dict], batch_size: int = 64) -> int:
    """Embed `chunks` and upsert into the configured Qdrant collection.

    Returns the number of points written.
    """
    if not chunks:
        return 0

    from qdrant_client.http import models as qm

    # Touch the embedder so the model is loaded once before timing the batch.
    get_embedder()
    ensure_collection()
    client = get_client()

    now = datetime.now(timezone.utc).isoformat()
    written = 0

    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        vectors = embed_batch([c["text"] for c in batch])
        points = []
        for c, vec in zip(batch, vectors):
            pid = _point_id_for(c["source_file"], c["chunk_index"], c["text"])
            payload = {
                "text": c["text"],
                "source_file": c["source_file"],
                "category": c["category"],
                "language": c["language"],
                "title": c["title"],
                "heading": c["heading"],
                "chunk_index": c["chunk_index"],
                "ingested_at": now,
            }
            points.append(qm.PointStruct(id=pid, vector=vec, payload=payload))
        client.upsert(
            collection_name=settings.qdrant_collection, points=points, wait=True
        )
        written += len(points)
        log.info("Upserted batch: %d / %d", written, len(chunks))

    return written


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------
def run_ingestion(kb_dir: Path | None = None) -> dict:
    """Top-level: load → chunk → upsert. Returns a summary dict."""
    docs = load_documents(kb_dir)
    chunks = chunk_documents(docs)
    written = upsert_to_qdrant(chunks)
    total = collection_count()
    summary = {
        "documents": len(docs),
        "chunks": len(chunks),
        "written": written,
        "collection_count": total,
    }
    log.info("Ingestion complete: %s", summary)
    return summary
