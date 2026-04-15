"""
BI metrics — aggregates over the measures/dimensions/date_columns detected
during onboarding (``bi_metadata.json``), sourced from PostgreSQL.

One SELECT per table with SUM/AVG for each measure plus row count; a second
SELECT collects MIN/MAX on the detected date columns. Results are bounded
(``max_measures_per_table``) to keep query size reasonable on wide schemas.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Dict, List, Optional

from app.db import artifacts as _artifacts
from app.db.connection import get_connection

logger = logging.getLogger(__name__)


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _qualified(full_table: str) -> str:
    if "." in full_table:
        schema, table = full_table.split(".", 1)
    else:
        schema, table = "public", full_table
    return f"{_q(schema)}.{_q(table)}"


def _group_by_table(items: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    by_table: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for it in items:
        t = it.get("table")
        if t:
            by_table[t].append(it)
    return by_table


def _aggregate_table(
    conn,
    table: str,
    measures: List[Dict[str, Any]],
    date_cols: List[Dict[str, Any]],
    max_measures: int,
) -> Dict[str, Any]:
    measures = measures[:max_measures]
    select_parts: List[str] = ["COUNT(*) AS __row_count"]
    for m in measures:
        col = m["column"]
        safe = col.replace(".", "_")
        select_parts.append(f"SUM({_q(col)}) AS {_q(f'sum_{safe}')}")
        select_parts.append(f"AVG({_q(col)}) AS {_q(f'avg_{safe}')}")
    for d in date_cols:
        col = d["column"]
        safe = col.replace(".", "_")
        select_parts.append(f"MIN({_q(col)}) AS {_q(f'min_{safe}')}")
        select_parts.append(f"MAX({_q(col)}) AS {_q(f'max_{safe}')}")

    sql = f"SELECT {', '.join(select_parts)} FROM {_qualified(table)}"
    cur = conn.cursor()
    try:
        cur.execute(sql)
        colnames = [c[0] for c in cur.description]
        row = cur.fetchone() or []
    finally:
        cur.close()

    result = dict(zip(colnames, row))
    row_count = int(result.pop("__row_count", 0) or 0)

    measure_stats: List[Dict[str, Any]] = []
    for m in measures:
        safe = m["column"].replace(".", "_")
        measure_stats.append({
            "column": m["column"],
            "label": m.get("label", m["column"]),
            "sum": _as_number(result.get(f"sum_{safe}")),
            "avg": _as_number(result.get(f"avg_{safe}")),
        })

    date_range: List[Dict[str, Any]] = []
    for d in date_cols:
        safe = d["column"].replace(".", "_")
        date_range.append({
            "column": d["column"],
            "min": _as_iso(result.get(f"min_{safe}")),
            "max": _as_iso(result.get(f"max_{safe}")),
        })

    return {
        "table": table,
        "row_count": row_count,
        "measures": measure_stats,
        "date_ranges": date_range,
    }


def _as_number(v: Any) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _as_iso(v: Any) -> Optional[str]:
    if v is None:
        return None
    try:
        return v.isoformat()
    except AttributeError:
        return str(v)


def compute_bi_metrics(
    bi_metadata: Optional[Dict[str, Any]] = None,
    max_measures_per_table: int = 20,
    table_allowlist: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Run per-table aggregates over the BI metadata.

    Args:
        bi_metadata: loaded ``bi_metadata.json``; if None, loads the latest artifact.
        max_measures_per_table: cap measures per SELECT (avoids 500-column queries).
        table_allowlist: optional list of ``schema.table`` names to restrict to
                         (e.g. tables referenced by the chosen perspective).
    """
    if bi_metadata is None:
        bi_metadata = _artifacts.latest_artifact("bi_metadata.json") or {}

    measures = _group_by_table(bi_metadata.get("measures", []))
    date_cols = _group_by_table(bi_metadata.get("date_columns", []))
    dimensions = _group_by_table(bi_metadata.get("dimensions", []))

    tables = set(measures) | set(date_cols)
    if table_allowlist:
        allow = set(table_allowlist)
        tables = {t for t in tables if t in allow}

    results: List[Dict[str, Any]] = []
    conn = get_connection()
    try:
        for table in sorted(tables):
            try:
                agg = _aggregate_table(
                    conn,
                    table,
                    measures.get(table, []),
                    date_cols.get(table, []),
                    max_measures_per_table,
                )
                agg["n_dimensions"] = len(dimensions.get(table, []))
                results.append(agg)
            except Exception as exc:
                logger.warning("BI aggregate failed for %s: %s", table, exc)
                try:
                    conn.rollback()
                except Exception:
                    pass
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return {
        "n_tables": len(results),
        "per_table": results,
        "totals": {
            "row_count": sum(r["row_count"] for r in results),
            "measures_aggregated": sum(len(r["measures"]) for r in results),
        },
    }
