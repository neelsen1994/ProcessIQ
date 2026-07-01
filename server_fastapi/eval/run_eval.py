"""KINCHI text-to-SQL eval harness runner.

Level 1 ("sql" mode) — dependency-free, no LLM required:
    Re-executes each golden item's `gold_sql` against the synthetic fixture
    and checks it still reproduces the pre-baked `expected` rows. This is a
    regression gate on the eval harness + fixture themselves (catches, e.g.,
    someone editing the fixture generator without updating golden answers).
    This is what CI runs on every push.

Level 2 ("agent" mode) — requires a reachable Ollama:
    For each golden item, asks the text-to-SQL stub (eval/agent_stub.py) to
    generate SQL from the *question alone*, executes what it produced against
    the fixture, and compares the result to `expected`. This is the real
    execution-accuracy metric for the agent's NL->SQL capability. Skips
    (exit 0) if no LLM is reachable, so it never blocks CI by default.

Usage:
    python eval/run_eval.py --mode sql
    python eval/run_eval.py --mode agent
    python eval/run_eval.py --mode all
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).parent))

from db import load_fixture_db, run_sql  # noqa: E402
from metrics import rows_match, summarize, to_markdown  # noqa: E402

GOLDEN_PATH = Path(__file__).parent / "golden_set.jsonl"
REPORT_PATH = Path(__file__).parent / "report.md"


def load_golden_set() -> List[Dict[str, Any]]:
    items = []
    with open(GOLDEN_PATH) as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def run_level1_sql(golden: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    conn = load_fixture_db()
    results = []
    for item in golden:
        try:
            actual = run_sql(conn, item["gold_sql"])
            passed = rows_match(actual, item["expected"])
            error = None
        except Exception as exc:  # noqa: BLE001
            actual, passed, error = None, False, str(exc)
        results.append(
            {
                "id": item["id"],
                "question": item["question"],
                "category": item["category"],
                "passed": passed,
                "actual": actual,
                "expected": item["expected"],
                "error": error,
            }
        )
    return results


def run_level2_agent(golden: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from agent_stub import generate_sql, is_llm_available

    if not is_llm_available():
        print("[eval] Level 2 skipped — no reachable Ollama at OLLAMA_HOST. "
              "Set OLLAMA_HOST/OLLAMA_MODEL and `ollama serve` to run this mode.")
        return []

    conn = load_fixture_db()
    results = []
    for item in golden:
        generated_sql = None
        try:
            generated_sql = generate_sql(item["question"])
            if not generated_sql:
                raise ValueError("model did not return a parseable SQL query")
            actual = run_sql(conn, generated_sql)
            passed = rows_match(actual, item["expected"])
            error = None
        except Exception as exc:  # noqa: BLE001
            actual, passed, error = None, False, str(exc)
        results.append(
            {
                "id": item["id"],
                "question": item["question"],
                "category": item["category"],
                "passed": passed,
                "generated_sql": generated_sql,
                "actual": actual,
                "expected": item["expected"],
                "error": error,
            }
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["sql", "agent", "all"], default="sql")
    parser.add_argument("--min-accuracy", type=float, default=1.0,
                         help="Minimum accuracy required for --mode sql to exit 0 (default 1.0)")
    parser.add_argument("--min-agent-accuracy", type=float, default=0.7,
                         help="Minimum accuracy required for --mode agent to exit 0 (default 0.7)")
    args = parser.parse_args()

    golden = load_golden_set()
    report_sections = []
    exit_code = 0

    if args.mode in ("sql", "all"):
        results = run_level1_sql(golden)
        summary = summarize(results)
        report_sections.append(to_markdown("sql (Level 1 — fixture regression gate)", results, summary))
        print(f"[eval] Level 1 (sql): {summary['passed']}/{summary['total']} "
              f"({summary['accuracy']:.0%})")
        if summary["accuracy"] < args.min_accuracy:
            exit_code = 1

    if args.mode in ("agent", "all"):
        results = run_level2_agent(golden)
        if results:
            summary = summarize(results)
            report_sections.append(to_markdown("agent (Level 2 — NL to SQL execution accuracy)", results, summary))
            print(f"[eval] Level 2 (agent): {summary['passed']}/{summary['total']} "
                  f"({summary['accuracy']:.0%})")
            if summary["accuracy"] < args.min_agent_accuracy:
                exit_code = 1

    if report_sections:
        REPORT_PATH.write_text("\n".join(report_sections))
        print(f"[eval] Report written to {REPORT_PATH}")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
