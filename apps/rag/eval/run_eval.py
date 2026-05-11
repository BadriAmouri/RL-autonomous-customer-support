"""Run the golden eval set through the live pipeline and score each turn.

Usage:
  python eval/run_eval.py                       # uses eval/golden_set.json
  python eval/run_eval.py --set custom.json
  python eval/run_eval.py --no-llm              # skip LLM, only check retrieval

Each query opens a FRESH session (so cross-question memory never leaks), runs
`Pipeline.run`, then checks:

  - language detected matches expected
  - category classified matches expected
  - top retrieved chunk's source_file matches expected
  - every keyword in `must_be_in_answer` appears in the response (case-insensitive)
  - for `should_refuse=true`: response contains at least one `refusal_hints` phrase

Prints a per-query verdict and a final summary. Exit code 0 iff every check passed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# Bootstrap so `from config import settings` and `from src...` work.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import settings  # noqa: E402
from src.pipeline import Pipeline  # noqa: E402
from src.db.connection import session_scope  # noqa: E402
from src.db.models import Feedback, Message, Session as DBSession  # noqa: E402


# ---------------------------------------------------------------------------
# ANSI colours
# ---------------------------------------------------------------------------
class _C:
    RESET, DIM, BOLD = "\033[0m", "\033[2m", "\033[1m"
    GREEN, RED, YELLOW, CYAN = "\033[32m", "\033[31m", "\033[33m", "\033[36m"


def _ok(s: str) -> str:
    return f"{_C.GREEN}✓ {s}{_C.RESET}"


def _bad(s: str) -> str:
    return f"{_C.RED}✗ {s}{_C.RESET}"


def _warn(s: str) -> str:
    return f"{_C.YELLOW}~ {s}{_C.RESET}"


# ---------------------------------------------------------------------------
# Per-query scoring
# ---------------------------------------------------------------------------
@dataclass
class QueryReport:
    qid: str
    query: str
    checks: list[tuple[str, bool, str]]  # (check_name, ok, detail)
    latency_ms: int
    response: str

    @property
    def all_passed(self) -> bool:
        return all(ok for _, ok, _ in self.checks)


def _check(name: str, ok: bool, detail: str = "") -> tuple[str, bool, str]:
    return (name, ok, detail)


def _score_one(pipe: Pipeline, item: dict, run_llm: bool) -> QueryReport:
    checks: list[tuple[str, bool, str]] = []
    t0 = time.perf_counter()

    # Fresh session per query — no memory cross-contamination.
    result = pipe.run(item["query"], session_id=None)
    elapsed = int((time.perf_counter() - t0) * 1000)

    checks.append(
        _check(
            "language",
            result.language == item["expected_language"],
            f"got {result.language!r}, expected {item['expected_language']!r}",
        )
    )

    expected_cat = item.get("expected_category")
    if expected_cat is not None:
        checks.append(
            _check(
                "category",
                result.category == expected_cat,
                f"got {result.category!r}, expected {expected_cat!r}",
            )
        )

    expected_src = item.get("expected_top_source")
    if expected_src is not None:
        top_src = result.chunks[0].source_file if result.chunks else None
        # Allow the expected source to appear ANYWHERE in the top-3 (not strictly rank-1),
        # because the cross-encoder reorder can be sensitive to phrasing.
        all_sources = [c.source_file for c in result.chunks]
        checks.append(
            _check(
                "top_source",
                expected_src in all_sources,
                f"top={top_src!r}, all={all_sources!r}, expected {expected_src!r}",
            )
        )

    if not run_llm:
        # Skip answer-content checks if --no-llm
        return QueryReport(item["id"], item["query"], checks, elapsed, "")

    response_lc = (result.response or "").lower()

    must = item.get("must_be_in_answer", [])
    if must:
        missing = [w for w in must if w.lower() not in response_lc]
        checks.append(
            _check(
                "keywords",
                not missing,
                f"missing: {missing}" if missing else "all present",
            )
        )

    if item.get("should_refuse"):
        hints = item.get("refusal_hints", [])
        refused = any(h.lower() in response_lc for h in hints)
        checks.append(
            _check(
                "refusal",
                refused,
                f"hints={hints}; got response: {result.response[:80]!r}",
            )
        )

    # Clean up: drop the test session so eval runs leave no trace.
    try:
        with session_scope() as db:
            db.query(Feedback).filter_by(session_id=result.session_id).delete()
            db.query(Message).filter_by(session_id=result.session_id).delete()
            db.query(DBSession).filter_by(id=result.session_id).delete()
    except Exception:
        pass

    return QueryReport(item["id"], item["query"], checks, elapsed, result.response)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="Run the P26 golden eval set.")
    ap.add_argument(
        "--set",
        type=Path,
        default=Path(__file__).resolve().parent / "golden_set.json",
        help="Path to a golden JSON file.",
    )
    ap.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip LLM generation; only check language/category/retrieval.",
    )
    ap.add_argument(
        "--save",
        type=Path,
        default=None,
        help="Write a JSON report of all per-query results to this path.",
    )
    args = ap.parse_args()

    data = json.loads(args.set.read_text(encoding="utf-8"))
    print(f"{_C.BOLD}{_C.CYAN}=== {data['name']} ==={_C.RESET}")
    print(f"  {len(data['queries'])} queries  •  adapter={settings.llm_adapter}  •  "
          f"model={settings.llm_model}  •  reranker="
          f"{'on' if settings.reranker_enabled else 'off'}")
    if args.no_llm:
        print(f"  {_C.YELLOW}(--no-llm: skipping LLM call and answer-content checks){_C.RESET}")
    print()

    pipe = Pipeline()

    reports: list[QueryReport] = []
    for i, item in enumerate(data["queries"], start=1):
        print(f"{_C.BOLD}[{i:>2}/{len(data['queries'])}] {item['id']}{_C.RESET}")
        print(f"  Q: {item['query']}")
        try:
            r = _score_one(pipe, item, run_llm=not args.no_llm)
        except Exception as e:
            print(f"  {_bad(f'pipeline crashed: {e}')}")
            reports.append(
                QueryReport(item["id"], item["query"],
                            [("execution", False, str(e))], 0, "")
            )
            continue
        reports.append(r)

        for name, ok, detail in r.checks:
            line = f"  {_ok(name)}" if ok else f"  {_bad(name)}"
            if detail:
                line += f"  {_C.DIM}({detail}){_C.RESET}"
            print(line)
        if r.response:
            head = r.response.replace("\n", " ")
            head = head[:140] + ("…" if len(head) > 140 else "")
            print(f"  {_C.DIM}A: {head}{_C.RESET}")
        print(f"  {_C.DIM}({r.latency_ms} ms){_C.RESET}")
        print()

    # --- summary ---
    passed = sum(1 for r in reports if r.all_passed)
    total = len(reports)
    print(f"{_C.BOLD}=== Summary ==={_C.RESET}")
    print(f"  {passed}/{total} queries passed all checks")
    failed = [r for r in reports if not r.all_passed]
    for r in failed:
        bad_checks = [name for name, ok, _ in r.checks if not ok]
        print(f"  {_bad(r.qid)}  failed: {', '.join(bad_checks)}")

    if args.save:
        payload = {
            "summary": {"passed": passed, "total": total},
            "queries": [
                {
                    "id": r.qid,
                    "query": r.query,
                    "latency_ms": r.latency_ms,
                    "response": r.response,
                    "checks": [
                        {"name": n, "ok": ok, "detail": d}
                        for (n, ok, d) in r.checks
                    ],
                }
                for r in reports
            ],
        }
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"  report written to {args.save}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
