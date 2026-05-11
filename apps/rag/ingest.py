"""CLI entry point: `python ingest.py [--kb-dir data/kb]`.

Idempotent: rerunning on an unchanged KB does not grow the collection.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Allow `from config import settings` from this top-level script.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import settings  # noqa: E402
from src.ingestor import run_ingestion  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingest the telecom KB into Qdrant.")
    ap.add_argument(
        "--kb-dir",
        type=Path,
        default=None,
        help=f"Path to the knowledge base directory (default: {settings.kb_path}).",
    )
    ap.add_argument(
        "-v", "--verbose", action="store_true", help="Verbose logging (DEBUG)."
    )
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else settings.log_level,
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        summary = run_ingestion(kb_dir=args.kb_dir)
    except Exception as e:  # surface a single readable line, no full traceback
        log = logging.getLogger("ingest")
        log.exception("Ingestion failed: %s", e)
        return 1

    print()
    print(f"  documents loaded   : {summary['documents']}")
    print(f"  chunks produced    : {summary['chunks']}")
    print(f"  points upserted    : {summary['written']}")
    print(f"  collection total   : {summary['collection_count']}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
