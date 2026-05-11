"""P26 — Phase 1 console loop.

Run a multi-turn telecom-support conversation against the local stack:
  - Postgres, Redis, Qdrant via `docker compose up -d`
  - Ingested KB via `python ingest.py`
  - A valid LLM_API_KEY in `.env` (or LLM_ADAPTER=ollama with Ollama running)

Each turn:
  1. Read a line from stdin
  2. `Pipeline.run(query, session_id)` does retrieval + memory + LLM
  3. Print the response and the citations
  4. Prompt for y/n feedback → SessionStore.log_feedback writes to Postgres
     AND mirrors to data/reward_log.jsonl

Type `:help` for slash-style commands, `:quit` (or Ctrl-D) to exit.
"""

from __future__ import annotations

import logging
import sys
import uuid
from pathlib import Path

# Make `config` and `src.*` importable when run as `python main.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import settings  # noqa: E402
from src.pipeline import Pipeline, PipelineResult  # noqa: E402
from src.session_store import get_session_store  # noqa: E402

log = logging.getLogger("p26")


# ---------------------------------------------------------------------------
# Tiny ANSI helpers — colourised output so the role of each line is obvious.
# ---------------------------------------------------------------------------
class _C:
    RESET = "\033[0m"
    DIM = "\033[2m"
    BOLD = "\033[1m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    MAGENTA = "\033[35m"
    BLUE = "\033[34m"


def _hdr(text: str) -> str:
    return f"{_C.BOLD}{_C.CYAN}{text}{_C.RESET}"


def _dim(text: str) -> str:
    return f"{_C.DIM}{text}{_C.RESET}"


# ---------------------------------------------------------------------------
# UJCS stub — strategy doc says return 1.0 in Phase 1; real UJCS in Phase 2.
# ---------------------------------------------------------------------------
def compute_ujcs_stub(_result: PipelineResult, _helpful: bool) -> float:
    return 1.0


# ---------------------------------------------------------------------------
# Per-turn IO
# ---------------------------------------------------------------------------
def _print_chunks(result: PipelineResult) -> None:
    if not result.chunks:
        print(_dim("  (no chunks were cited)"))
        return
    print(f"{_C.BOLD}{_C.BLUE}  Cited {len(result.chunks)} chunk(s):{_C.RESET}")
    for i, c in enumerate(result.chunks, start=1):
        header = (
            f"  {_C.BOLD}{_C.BLUE}[{i}]{_C.RESET} "
            f"{_C.BLUE}{c.source_file}{_C.RESET}  "
            f"{_C.DIM}— {c.heading}  (score={c.score:.3f}){_C.RESET}"
        )
        print(header)
        # Each chunk's text on its own indented block, in blue, one line per
        # source paragraph so it's easy to scan.
        body = c.text.strip()
        for line in body.splitlines():
            if line.strip():
                print(f"      {_C.BLUE}{line}{_C.RESET}")


def _ask_feedback() -> bool | None:
    """Return True/False/None (skipped)."""
    while True:
        try:
            raw = input(f"{_C.YELLOW}  Was this helpful? [y/n/skip] {_C.RESET}").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False
        if raw in ("", "s", "skip"):
            return None


def _do_one_turn(pipe: Pipeline, session_id: uuid.UUID, query: str) -> uuid.UUID:
    """Run one turn end-to-end. Returns the (possibly newly-created) session_id."""
    print()
    try:
        result = pipe.run(query, session_id=session_id)
    except Exception as e:
        print(f"{_C.RED}  ! pipeline failed: {e}{_C.RESET}")
        return session_id

    if result.error:
        print(f"{_C.RED}  ! LLM error: {result.error}{_C.RESET}")
        print(_dim(f"  (session_id={result.session_id}, your turn was still logged)"))
        return result.session_id

    print(f"{_C.GREEN}agent ({result.language}/{result.category}):{_C.RESET}")
    print(result.response)
    print()
    _print_chunks(result)
    print(_dim(
        f"  latency={result.latency_ms}ms"
        f"  summary_triggered={result.summary_triggered}"
        f"  session={result.session_id}"
    ))

    # L4 feedback collection (per validation checklist).
    helpful = _ask_feedback()
    if helpful is not None:
        ujcs = compute_ujcs_stub(result, helpful)
        reward = 1.0 if helpful else 0.0
        get_session_store().log_feedback(
            session_id=result.session_id,
            message_id=result.assistant_message_id,
            helpful=helpful,
            ujcs_score=ujcs,
            reward=reward,
            extra_jsonl_fields={
                "category": result.category,
                "language": result.language,
                "latency_ms": result.latency_ms,
                "top_chunks": [
                    f"{c.source_file}#{c.extra.get('chunk_index')}"
                    for c in result.chunks
                ],
            },
        )
        verdict = "👍" if helpful else "👎"
        print(_dim(f"  feedback logged: {verdict}"))

    return result.session_id


# ---------------------------------------------------------------------------
# Slash commands
# ---------------------------------------------------------------------------
def _handle_command(cmd: str, session_id: uuid.UUID | None) -> tuple[bool, uuid.UUID | None]:
    """Return (continue_loop, new_session_id)."""
    cmd = cmd.strip().lower()
    if cmd in (":q", ":quit", ":exit"):
        return False, session_id
    if cmd == ":help":
        print(_dim(
            "  :help          this message\n"
            "  :new           start a new session (forgets context)\n"
            "  :session       print the current session_id\n"
            "  :history       print this session's turns from the store\n"
            "  :quit          exit (also Ctrl-D)"
        ))
        return True, session_id
    if cmd == ":new":
        print(_dim("  -> new session started; history reset."))
        return True, None
    if cmd == ":session":
        print(_dim(f"  session_id = {session_id}"))
        return True, session_id
    if cmd == ":history":
        if session_id is None:
            print(_dim("  (no session yet)"))
            return True, session_id
        hist = get_session_store().get_history(session_id)
        if not hist:
            print(_dim("  (empty)"))
        else:
            for t in hist:
                tag = _C.CYAN if t["role"] == "user" else _C.GREEN
                print(f"  {tag}{t['role']}:{_C.RESET} {t['content']}")
        return True, session_id
    print(f"{_C.RED}  unknown command: {cmd}. type :help{_C.RESET}")
    return True, session_id


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main() -> int:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    print(_hdr("P26 — Telecom Support (Phase 1 console)"))
    print(_dim(
        f"  adapter={settings.llm_adapter}  model={settings.llm_model}\n"
        f"  collection={settings.qdrant_collection}  "
        f"reranker={'on' if settings.reranker_enabled else 'off'}\n"
        f"  type :help for commands, :quit or Ctrl-D to exit"
    ))

    pipe = Pipeline()
    session_id: uuid.UUID | None = None

    while True:
        try:
            line = input(f"{_C.MAGENTA}you> {_C.RESET}")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line.strip():
            continue

        if line.startswith(":"):
            cont, session_id = _handle_command(line, session_id)
            if not cont:
                break
            continue

        session_id = _do_one_turn(pipe, session_id, line)

    print(_dim("goodbye."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
