"""
Data-quality checks over an event log plus the originating perspective.

Reports:
  - Single-event cases (traces of length 1)
  - Cases with non-monotonic timestamps (out-of-order events)
  - Duplicate (case_id, activity, timestamp) rows
  - NULL-timestamp ratio per source table (from Postgres)
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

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


def log_dq(log) -> Dict[str, Any]:
    single_event = 0
    out_of_order = 0
    dup_events = 0
    seen = set()
    for case in log:
        if len(case) <= 1:
            single_event += 1
            continue
        prev = None
        for ev in case:
            ts = ev["time:timestamp"]
            act = ev["concept:name"]
            cid = case.attributes.get("concept:name")
            key = (cid, act, ts)
            if key in seen:
                dup_events += 1
            else:
                seen.add(key)
            if prev is not None and ts < prev:
                out_of_order += 1
                break
            prev = ts
    return {
        "single_event_cases": single_event,
        "out_of_order_cases": out_of_order,
        "duplicate_events": dup_events,
    }


def source_table_dq(perspective: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """For each activity_table, compute row count and NULL-timestamp ratio."""
    if not perspective:
        return []
    out: List[Dict[str, Any]] = []
    conn = get_connection()
    try:
        for at in perspective.get("activity_tables", []):
            table = at["table"]
            case_col = at["case_id_column"]
            for ev in at.get("events", []):
                ts_col = ev.get("timestamp_column")
                if not ts_col:
                    continue
                sql = (
                    f"SELECT COUNT(*) AS n, "
                    f"SUM(CASE WHEN {_q(ts_col)} IS NULL THEN 1 ELSE 0 END) AS null_ts, "
                    f"SUM(CASE WHEN {_q(case_col)} IS NULL THEN 1 ELSE 0 END) AS null_case "
                    f"FROM {_qualified(table)}"
                )
                cur = conn.cursor()
                try:
                    cur.execute(sql)
                    n, null_ts, null_case = cur.fetchone() or (0, 0, 0)
                finally:
                    cur.close()
                n = int(n or 0)
                null_ts = int(null_ts or 0)
                null_case = int(null_case or 0)
                out.append({
                    "table": table,
                    "activity": ev.get("activity"),
                    "timestamp_column": ts_col,
                    "row_count": n,
                    "null_timestamp_ratio": round(null_ts / n, 4) if n else 0.0,
                    "null_case_id_ratio": round(null_case / n, 4) if n else 0.0,
                })
    except Exception as exc:
        logger.warning("Source-table DQ failed: %s", exc)
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return out
