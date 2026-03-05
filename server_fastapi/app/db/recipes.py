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

_TIMESTAMP_TYPES = {"timestamp without time zone", "timestamp with time zone", "date", "timestamptz"}
_ID_LIKE = re.compile(r"(nr|id|_id|_nr|_no|num|number|_num|code|_code)$", re.I)
_AMOUNT_LIKE = re.compile(r"(betrag|amount|price|preis|summe|sum|kosten|cost|revenue|wert|value)", re.I)
_STATUS_LIKE = re.compile(r"(status|zustand|state|phase|art|type|typ|flag|kz)", re.I)
_RESOURCE_LIKE = re.compile(r"(user|nutzer|benutzer|mitarbeiter|person|resource|agent|employee|owner|assigned)", re.I)
_ACTIVITY_LIKE = re.compile(r"(activity|aktivitaet|aktivität|aktion|action|event|ereignis|type|art|typ|phase|step|schritt)", re.I)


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

def generate_event_log_recipes(
    tables: List[Dict[str, Any]],
    descriptions: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Heuristically generate candidate event-log recipes from schema + optional LLM descriptions.

    Returns a list of recipe dicts:
      {
        table, case_id_column, activity_column, activity_label,
        timestamp_column, resource_column,
        completed_cases_filter, confidence, notes
      }
    """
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

        # Timestamp: prefer a "created/datum/date/timestamp"-named col
        PREFERRED_TS = re.compile(r"(datum|date|created|timestamp|zeit|time|start)", re.I)
        ts_col = next((n for n in ts_cols if PREFERRED_TS.search(n)), ts_cols[0])

        # Activity: look for an activity/status/type column
        activity_col = next(
            (n for n in col_names if _ACTIVITY_LIKE.search(n) and not _col_is_timestamp(col_by_name[n])),
            None,
        )
        if activity_col is None:
            activity_col = next(
                (n for n in col_names if _STATUS_LIKE.search(n) and _col_is_text(col_by_name[n])),
                None,
            )

        # Resource
        resource_col = next(
            (n for n in col_names if _RESOURCE_LIKE.search(n) and not _col_is_timestamp(col_by_name[n])),
            None,
        )

        # Confidence scoring
        confidence = 0.5
        notes: List[str] = []

        if pk_cols and case_id == pk_cols[0]:
            confidence += 0.15
            notes.append("PK used as case_id")
        if activity_col:
            confidence += 0.15
            notes.append(f"Activity column detected: {activity_col}")
        else:
            notes.append("No activity column found — each row will be treated as a single event")
        if len(ts_cols) > 1:
            notes.append(f"Multiple timestamp columns found: {ts_cols}")
        if resource_col:
            confidence += 0.05
            notes.append(f"Resource column detected: {resource_col}")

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
                "confidence": round(min(1.0, confidence), 3),
                "notes": notes,
            }
        )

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
