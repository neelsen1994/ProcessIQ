"""
Event-log recipe generation and BI metadata extraction.
These are heuristic + LLM-assisted (optional) functions that work on
the outputs of schema.introspect_schema() and descriptions.describe_tables().
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ─── Column-type heuristics ───────────────────────────────────────────────────

_TIMESTAMP_TYPES = {
    "timestamp without time zone",
    "timestamp with time zone",
    "date",
    "timestamptz",
    "timestamp",   # Firebird native name (type 35)
    "time",        # Firebird TIME type (type 13)
}
_ID_LIKE = re.compile(r"(nr|id|_id|_nr|_no|num|number|_num|code|_code)$", re.I)
_AMOUNT_LIKE = re.compile(r"(betrag|amount|price|preis|summe|sum|kosten|cost|revenue|wert|value)", re.I)
_STATUS_LIKE = re.compile(r"(status|zustand|state|phase|art|type|typ|flag|kz)", re.I)
_RESOURCE_LIKE = re.compile(r"(user|nutzer|benutzer|mitarbeiter|person|resource|agent|employee|owner|assigned)", re.I)
_ACTIVITY_LIKE = re.compile(r"(activity|aktivitaet|aktivität|aktion|action|event|ereignis|type|art|typ|phase|step|schritt)", re.I)
_BAD_TS_NAMES = re.compile(r"(geburtstag|birthday|geburt|birth|todestag|death)", re.I)

# Minimum thresholds for data-level validation
_MIN_TS_FILL_RATIO = 0.10       # at least 10 % non-NULL timestamps
_MIN_ACT_DISTINCT = 2           # at least 2 distinct activity values


def _col_is_timestamp(col_meta: Dict[str, Any]) -> bool:
    dt = (col_meta.get("data_type") or "").lower()
    udt = (col_meta.get("udt_name") or "").lower()
    return dt in _TIMESTAMP_TYPES or udt in {"timestamptz", "timestamp"}


def _col_is_numeric(col_meta: Dict[str, Any]) -> bool:
    dt = (col_meta.get("data_type") or "").lower()
    return "int" in dt or "numeric" in dt or "decimal" in dt or "float" in dt or "real" in dt or "double" in dt


def _col_is_text(col_meta: Dict[str, Any]) -> bool:
    dt = (col_meta.get("data_type") or "").lower()
    return "char" in dt or "text" in dt


# ─── Event-log recipe heuristics ─────────────────────────────────────────────

def _query_ts_fill(cur, schema: str, table: str, ts_cols: List[str]) -> Dict[str, float]:
    """Return {col_name: fill_ratio} for each timestamp column (0.0–1.0)."""
    fills: Dict[str, float] = {}
    for col in ts_cols:
        try:
            cur.execute(
                f'SELECT COUNT("{col}"), COUNT(*) FROM "{schema}"."{table}"'
            )
            non_null, total = cur.fetchone()
            fills[col] = non_null / total if total else 0.0
        except Exception:
            fills[col] = 0.0
    return fills


def _query_act_stats(
    cur, schema: str, table: str, col: str,
) -> tuple:
    """Return (distinct_count, top_values) for an activity candidate column."""
    try:
        cur.execute(f'SELECT COUNT(DISTINCT "{col}") FROM "{schema}"."{table}"')
        distinct = cur.fetchone()[0]
        cur.execute(
            f'SELECT "{col}"::text, COUNT(*) c FROM "{schema}"."{table}" '
            f'WHERE "{col}" IS NOT NULL GROUP BY 1 ORDER BY c DESC LIMIT 5'
        )
        top_vals = cur.fetchall()
        return distinct, top_vals
    except Exception:
        return 0, []


def generate_event_log_recipes(
    tables: List[Dict[str, Any]],
    descriptions: Optional[List[Dict[str, Any]]] = None,
    conn: Any = None,
) -> List[Dict[str, Any]]:
    """
    Heuristically generate candidate event-log recipes from schema + optional LLM descriptions.

    When *conn* is provided, runs lightweight queries per table to validate
    timestamp fill-rate and activity-column cardinality — producing much more
    reliable recipes than pure name-matching alone.

    Returns a list of recipe dicts:
      {
        table, case_id_column, activity_column, activity_label,
        timestamp_column, resource_column,
        completed_cases_filter, confidence, notes
      }
    """
    cur = conn.cursor() if conn else None

    desc_map: Dict[str, Dict[str, Any]] = {}
    if descriptions:
        for d in descriptions:
            t = d.get("_table", "")
            if t:
                desc_map[t] = d

    recipes: List[Dict[str, Any]] = []

    for t in tables:
        schema = t.get("schema", "")
        table = t.get("table", "")
        full_name = f"{schema}.{table}"
        cols_meta = t.get("columns_meta") or []
        pk_cols = t.get("primary_key") or []

        col_by_name = {c["name"]: c for c in cols_meta}
        col_names = [c["name"] for c in cols_meta]

        # We need at least one timestamp column to propose a recipe
        ts_cols = [c["name"] for c in cols_meta if _col_is_timestamp(c)]
        if not ts_cols:
            continue

        # Case-ID: prefer the PK; if composite PK, take first element
        case_id = pk_cols[0] if pk_cols else None
        if case_id is None:
            # fallback: any column matching id pattern
            id_candidates = [n for n in col_names if _ID_LIKE.search(n)]
            if id_candidates:
                case_id = id_candidates[0]
        if case_id is None:
            continue

        # ── Timestamp selection ──────────────────────────────────────────
        # Filter out semantically wrong names (e.g. geburtstag / birthday)
        viable_ts = [n for n in ts_cols if not _BAD_TS_NAMES.search(n)]
        if not viable_ts:
            viable_ts = ts_cols  # fallback to all if everything was filtered

        # Data-level: pick the timestamp with the best non-NULL fill rate
        ts_fills: Dict[str, float] = {}
        if cur:
            ts_fills = _query_ts_fill(cur, schema, table, viable_ts)
            # Keep only columns above the minimum fill threshold
            good_ts = [n for n in viable_ts if ts_fills.get(n, 0) >= _MIN_TS_FILL_RATIO]
            if good_ts:
                viable_ts = good_ts

        PREFERRED_TS = re.compile(r"(datum|date|created|timestamp|zeit|time|start)", re.I)
        if ts_fills:
            # Among viable, prefer name-match; break ties by fill rate
            preferred = [n for n in viable_ts if PREFERRED_TS.search(n)]
            pool = preferred if preferred else viable_ts
            ts_col = max(pool, key=lambda n: ts_fills.get(n, 0))
        else:
            ts_col = next((n for n in viable_ts if PREFERRED_TS.search(n)), viable_ts[0])

        # ── Activity selection ───────────────────────────────────────────
        # FIX: exclude the chosen case_id from activity candidates
        activity_col = next(
            (n for n in col_names
             if n != case_id
             and _ACTIVITY_LIKE.search(n)
             and not _col_is_timestamp(col_by_name[n])),
            None,
        )
        if activity_col is None:
            activity_col = next(
                (n for n in col_names
                 if n != case_id
                 and _STATUS_LIKE.search(n)
                 and _col_is_text(col_by_name[n])),
                None,
            )

        # Data-level: reject activity columns that are all-NULL or have < 2 distinct values
        act_distinct = None
        act_top = None
        if activity_col and cur:
            act_distinct, act_top = _query_act_stats(cur, schema, table, activity_col)
            if act_distinct < _MIN_ACT_DISTINCT:
                logger.info(
                    "%s: activity column '%s' has %d distinct value(s) — rejected",
                    full_name, activity_col, act_distinct,
                )
                activity_col = None

        # Resource
        resource_col = next(
            (n for n in col_names if _RESOURCE_LIKE.search(n) and not _col_is_timestamp(col_by_name[n])),
            None,
        )

        # ── Confidence scoring ───────────────────────────────────────────
        confidence = 0.5
        notes: List[str] = []

        if pk_cols and case_id == pk_cols[0]:
            confidence += 0.15
            notes.append("PK used as case_id")

        if activity_col:
            confidence += 0.15
            notes.append(f"Activity column detected: {activity_col}")
            if act_distinct is not None:
                notes.append(f"  → {act_distinct} distinct values, top: {act_top}")
        else:
            notes.append("No activity column found — each row will be treated as a single event")

        # Timestamp fill info
        fill = ts_fills.get(ts_col)
        if fill is not None:
            notes.append(f"Timestamp '{ts_col}' fill: {fill:.0%}")
            if fill < 0.5:
                confidence -= 0.1
                notes.append("  → low fill — confidence penalised")
            if fill == 0.0:
                confidence -= 0.15
                notes.append("  → 0% fill — recipe likely unusable")

        if len(ts_cols) > 1:
            notes.append(f"Multiple timestamp columns found: {ts_cols}")
        if resource_col:
            confidence += 0.05
            notes.append(f"Resource column detected: {resource_col}")

        # Penalise 1-row-per-case tables with no activity
        row_count = t.get("row_count", 0)
        if not activity_col and row_count > 0:
            # Check if case_id is unique-per-row (PK = each row is its own case)
            if case_id in (pk_cols[:1] if pk_cols else []):
                confidence -= 0.2
                notes.append("case_id is PK and no activity — every row = single-event case (useless for PM)")

        # Use LLM description hints if available
        desc = desc_map.get(full_name, {})
        if desc:
            llm_events = desc.get("suggested_activity_events") or []
            if llm_events:
                ev = llm_events[0]
                if ev.get("timestamp_column") and ev["timestamp_column"] in col_by_name:
                    ts_col = ev["timestamp_column"]
                    notes.append(f"LLM suggested timestamp: {ts_col}")
                confidence = min(1.0, confidence + 0.1)
                notes.append("LLM description available")

        # Completed-cases filter heuristic: look for a status-like column with terminal values
        completed_filter = None
        status_cols = [n for n in col_names if _STATUS_LIKE.search(n) and _col_is_text(col_by_name[n])]
        if status_cols:
            completed_filter = {
                "hint": f"Filter by {status_cols[0]} for terminal status values",
                "column": status_cols[0],
                "note": "Inspect distinct values to identify completion states",
            }

        recipes.append(
            {
                "table": full_name,
                "case_id_column": case_id,
                "activity_column": activity_col,
                "activity_label": None if activity_col else table,
                "timestamp_column": ts_col,
                "resource_column": resource_col,
                "completed_cases_filter": completed_filter,
                "confidence": round(max(0.0, min(1.0, confidence)), 3),
                "notes": notes,
            }
        )

    if cur:
        cur.close()

    logger.info("Generated %d event-log recipes", len(recipes))
    return recipes


# ─── BI metadata heuristics ───────────────────────────────────────────────────

def generate_bi_metadata(
    tables: List[Dict[str, Any]],
    descriptions: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Heuristically extract BI measures, dimensions, and date columns from schema.

    Returns:
      {measures: [...], dimensions: [...], date_columns: [...]}
    """
    desc_map: Dict[str, Dict[str, Any]] = {}
    if descriptions:
        for d in descriptions:
            t = d.get("_table", "")
            if t:
                desc_map[t] = d

    measures: List[Dict[str, Any]] = []
    dimensions: List[Dict[str, Any]] = []
    date_columns: List[Dict[str, Any]] = []

    for t in tables:
        schema = t.get("schema", "")
        table = t.get("table", "")
        full_name = f"{schema}.{table}"
        pk_cols = set(t.get("primary_key") or [])
        fk_cols = {fk["column"] for fk in (t.get("foreign_keys") or [])}
        cols_meta = t.get("columns_meta") or []

        desc = desc_map.get(full_name, {})
        llm_key_cols = {kc["name"]: kc for kc in (desc.get("key_columns") or [])}

        for cm in cols_meta:
            col = cm["name"]
            dt = (cm.get("data_type") or "").lower()
            udt = (cm.get("udt_name") or "").lower()

            # Date/timestamp columns
            if _col_is_timestamp(cm):
                date_columns.append({"table": full_name, "column": col, "data_type": dt})
                dimensions.append(
                    {
                        "column": col,
                        "table": full_name,
                        "label": col.replace("_", " ").title(),
                        "type": "date",
                    }
                )
                continue

            # Numeric measures (not PK/FK)
            if _col_is_numeric(cm) and col not in pk_cols and col not in fk_cols:
                # Check if it looks like an amount/revenue col
                if _AMOUNT_LIKE.search(col):
                    agg = "sum"
                    label = col.replace("_", " ").title()
                else:
                    agg = "sum" if "count" not in col.lower() else "count"
                    label = col.replace("_", " ").title()

                # Override with LLM hints
                llm_info = llm_key_cols.get(col)
                if llm_info and llm_info.get("role") == "amount":
                    agg = "sum"

                measures.append(
                    {
                        "column": col,
                        "table": full_name,
                        "label": label,
                        "aggregation_hint": agg,
                    }
                )
                continue

            # Categorical dimensions (text, not PK)
            if _col_is_text(cm) and col not in pk_cols:
                dimensions.append(
                    {
                        "column": col,
                        "table": full_name,
                        "label": col.replace("_", " ").title(),
                        "type": "categorical",
                    }
                )
                continue

            # ID / FK dimensions
            if (col in fk_cols or _ID_LIKE.search(col)) and col not in pk_cols:
                dimensions.append(
                    {
                        "column": col,
                        "table": full_name,
                        "label": col.replace("_", " ").title(),
                        "type": "id",
                    }
                )

    logger.info(
        "BI metadata: %d measures, %d dimensions, %d date_columns",
        len(measures),
        len(dimensions),
        len(date_columns),
    )
    return {
        "measures": measures,
        "dimensions": dimensions,
        "date_columns": date_columns,
    }
