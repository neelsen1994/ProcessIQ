"""Metrics for the KINCHI text-to-SQL eval harness.

Kept dependency-free (stdlib only) so Level 1 (SQL-execution accuracy) can
run in CI without installing anything beyond Python itself. Swap in Ragas /
DeepEval here later for LLM-as-judge groundedness/faithfulness scoring —
see eval/README.md.
"""
from __future__ import annotations

from typing import Any, Dict, List

NUMERIC_TOL = 0.01  # absolute tolerance for float comparisons (rounding noise)


def _values_match(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= NUMERIC_TOL
    return str(a).strip().lower() == str(b).strip().lower()


def rows_match(actual: List[Dict[str, Any]], expected: List[Dict[str, Any]]) -> bool:
    """Order-insensitive, column-name-insensitive row comparison with numeric tolerance.

    Execution accuracy (the standard text-to-SQL metric) only cares whether
    the returned *values* match, not whether column aliases or row order do.
    """
    if len(actual) != len(expected):
        return False

    def _row_values(row: Dict[str, Any]) -> List[Any]:
        return [row[k] for k in sorted(row.keys())]

    def _row_key(row: Dict[str, Any]) -> tuple:
        return tuple(str(v) for v in _row_values(row))

    actual_sorted = sorted(actual, key=_row_key)
    expected_sorted = sorted(expected, key=_row_key)

    for a_row, e_row in zip(actual_sorted, expected_sorted):
        a_vals = _row_values(a_row)
        e_vals = _row_values(e_row)
        if len(a_vals) != len(e_vals):
            return False
        if not all(_values_match(a, e) for a, e in zip(a_vals, e_vals)):
            return False
    return True


def summarize(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    accuracy = round(passed / total, 4) if total else 0.0
    by_category: Dict[str, Dict[str, int]] = {}
    for r in results:
        cat = r["category"]
        by_category.setdefault(cat, {"passed": 0, "total": 0})
        by_category[cat]["total"] += 1
        if r["passed"]:
            by_category[cat]["passed"] += 1
    return {
        "total": total,
        "passed": passed,
        "accuracy": accuracy,
        "by_category": by_category,
    }


def to_markdown(mode: str, results: List[Dict[str, Any]], summary: Dict[str, Any]) -> str:
    lines = [f"## Eval results — `{mode}` mode", ""]
    lines.append(f"**Execution accuracy: {summary['passed']}/{summary['total']} "
                  f"({summary['accuracy']:.0%})**")
    lines.append("")
    lines.append("| id | category | passed | question |")
    lines.append("|----|----------|:------:|----------|")
    for r in results:
        mark = "✅" if r["passed"] else "❌"
        lines.append(f"| {r['id']} | {r['category']} | {mark} | {r['question']} |")
    lines.append("")
    lines.append("### By category")
    lines.append("| category | passed | total |")
    lines.append("|----------|:------:|:-----:|")
    for cat, stats in summary["by_category"].items():
        lines.append(f"| {cat} | {stats['passed']} | {stats['total']} |")
    return "\n".join(lines) + "\n"
