"""
Process-perspective detection for event log assembly.

A "perspective" answers the question: "What is a case in my process?"
The same ERP database can yield multiple perspectives:
  - Project process  → case_id = projektnr
  - Customer process → case_id = kundennr
  - Vendor process   → case_id = lieferantnr
  - Employee process → case_id = mitarbeiternr

Algorithm
---------
1. Build a column-name → [tables] index across all introspected tables.
2. Score each candidate column by coverage (how many tables contain it).
3. Identify the anchor table (where the column is a PK — the master entity).
4. For each activity table (where column appears as non-PK + has timestamps),
   enumerate multi-event mappings: one event per distinct timestamp column.
5. Return perspectives ranked by coverage score.
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ─── Heuristics ───────────────────────────────────────────────────────────────

# Column names that are strong case-ID candidates.
# Two strategies:
#   1. Domain word + ID suffix  (e.g. projektnr, kundennr, auftragsnr)
#   2. Short ERP abbreviations that end in "nr" or "id" (e.g. adnr, montnr, filialnr)
_CASE_ID_PATTERNS = re.compile(
    r"("
    # Domain-word prefixes (long form)
    r"(projekt|project|auftrag|order|kunden?|customer|client|"
    r"liefer|vendor|supplier|mitarbeiter|employee|personal|"
    r"rechnung|invoice|bestellung|purchase|fall|case|vorgang|process|"
    r"mandant|filial|ad|mont|artikel|maschine|anlage|kostenstelle|"
    r"lfd|extern|nummer)"
    r".*(nr|id|_id|num|number|no)$"
    r"|"
    # Bare abbreviations: any token that IS just Xnr or Xid (2-12 chars total)
    r"^[a-z]{2,10}(nr|id)$"
    r")",
    re.I,
)

# Minimum number of tables a column must appear in to be a perspective candidate
_MIN_COVERAGE = 3

# Timestamp column types
_TIMESTAMP_TYPES = {
    "timestamp without time zone",
    "timestamp with time zone",
    "date",
    "timestamptz",
}

# Patterns for deriving human-readable activity names from timestamp column names
_ACTIVITY_LABEL_MAP = [
    (re.compile(r"erstell|creat|anlage|anlege",          re.I), "Created"),
    (re.compile(r"buchung|book|post",                    re.I), "Booked"),
    (re.compile(r"zahlung|zahl|paid|payment",            re.I), "Paid"),
    (re.compile(r"abschluss|complet|finish|abgeschloss", re.I), "Completed"),
    (re.compile(r"genehm|approv|freigabe",               re.I), "Approved"),
    (re.compile(r"storno|cancel|annull",                 re.I), "Cancelled"),
    (re.compile(r"liefer|deliver|versand|ship",          re.I), "Delivered"),
    (re.compile(r"eingang|receipt|receive|empfang",      re.I), "Received"),
    (re.compile(r"start|begin|beginn",                   re.I), "Started"),
    (re.compile(r"end|ende|stop|abbruch",                re.I), "Ended"),
    (re.compile(r"update|aktuali|änder|change",          re.I), "Updated"),
    (re.compile(r"datum|date|zeit|time|timestamp",       re.I), "Recorded"),
]

_PERSPECTIVE_LABEL_MAP = [
    (re.compile(r"projekt|project",           re.I), "project",    "Project Process"),
    (re.compile(r"auftrag|order",             re.I), "order",      "Order Process"),
    (re.compile(r"kunden?|customer|client",   re.I), "customer",   "Customer Process"),
    (re.compile(r"liefer|vendor|supplier",    re.I), "vendor",     "Vendor / Supplier Process"),
    (re.compile(r"mitarbeiter|employee|personal", re.I), "employee","Employee Process"),
    (re.compile(r"rechnung|invoice",          re.I), "invoice",    "Invoice Process"),
    (re.compile(r"bestellung|purchase",       re.I), "purchase",   "Purchase Process"),
    (re.compile(r"mandant",                   re.I), "client",     "Client / Mandant Process"),
    (re.compile(r"filial",                    re.I), "branch",     "Branch / Filiale Process"),
    (re.compile(r"artikel|materi",            re.I), "material",   "Material / Article Process"),
    (re.compile(r"maschine|anlage",           re.I), "asset",      "Machine / Asset Process"),
    (re.compile(r"kostenstelle",              re.I), "cost_center","Cost Centre Process"),
    (re.compile(r"^lfdnr$|^lfd",             re.I), "sequence",   "Sequential Record Process"),
    (re.compile(r"^adnr$",                   re.I), "address",    "Address Process"),
    (re.compile(r"^montnr$",                 re.I), "month",      "Monthly Record Process"),
    (re.compile(r"vorgang|process|fall|case", re.I), "case",      "Generic Case Process"),
]


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _is_timestamp_col(col_meta: Dict[str, Any]) -> bool:
    dt = (col_meta.get("data_type") or "").lower()
    udt = (col_meta.get("udt_name") or "").lower()
    return dt in _TIMESTAMP_TYPES or udt in {"timestamptz", "timestamp"}


def _activity_label(ts_col_name: str, table_name: str) -> str:
    """Derive a human-readable activity label from a timestamp column name."""
    for pattern, label in _ACTIVITY_LABEL_MAP:
        if pattern.search(ts_col_name):
            return label
    # fallback: title-case the column name
    return ts_col_name.replace("_", " ").title()


def _perspective_meta(col_name: str) -> tuple[str, str]:
    """Return (perspective_id, perspective_label) for a case_id column name."""
    for pattern, pid, plabel in _PERSPECTIVE_LABEL_MAP:
        if pattern.search(col_name):
            return pid, plabel
    # Generic fallback
    return col_name.rstrip("_idnr").lower() or "unknown", f"{col_name} Process"


# ─── Public API ───────────────────────────────────────────────────────────────

def detect_perspectives(
    tables: List[Dict[str, Any]],
    descriptions: Optional[List[Dict[str, Any]]] = None,
    min_coverage: int = _MIN_COVERAGE,
) -> List[Dict[str, Any]]:
    """
    Detect candidate process perspectives from the introspected schema.

    Args:
        tables:       Output of schema.introspect_schema().
        descriptions: Optional LLM table descriptions to enrich activity labels.
        min_coverage: Minimum number of tables a column must appear in.

    Returns:
        List of perspective dicts, sorted by coverage (descending):
        {
          perspective_id, label, case_id_column,
          anchor_table,       # table where column is PK (master entity)
          coverage,           # number of tables containing this column
          activity_tables: [
            {
              table, timestamp_columns,
              events: [{activity, timestamp_column}]
            }
          ],
          confidence, notes
        }
    """
    desc_map: Dict[str, Dict[str, Any]] = {}
    if descriptions:
        for d in descriptions:
            key = d.get("_table", "")
            if key:
                desc_map[key] = d

    # Index: col_name → list of (full_table_name, is_pk, has_timestamps, ts_cols)
    col_index: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for t in tables:
        schema = t.get("schema", "public")
        table = t.get("table", "")
        full = f"{schema}.{table}"
        pk_set = set(t.get("primary_key") or [])
        cols_meta = t.get("columns_meta") or []

        col_names = {c["name"] for c in cols_meta}
        ts_cols = [c["name"] for c in cols_meta if _is_timestamp_col(c)]

        for col in col_names:
            col_index[col].append({
                "full_table": full,
                "is_pk": col in pk_set,
                "ts_cols": ts_cols,
                "has_timestamps": len(ts_cols) > 0,
            })

    # Score candidate case-ID columns
    candidates: List[Dict[str, Any]] = []

    for col_name, entries in col_index.items():
        # Must match a known ID pattern
        if not _CASE_ID_PATTERNS.search(col_name):
            continue

        coverage = len(entries)
        if coverage < min_coverage:
            continue

        # Find anchor table (where column is PK)
        anchor_tables = [e["full_table"] for e in entries if e["is_pk"]]
        anchor_table = anchor_tables[0] if anchor_tables else None

        # Activity tables: column appears as non-PK AND table has timestamp cols
        activity_table_entries = [
            e for e in entries if not e["is_pk"] and e["has_timestamps"]
        ]

        if not activity_table_entries:
            continue  # No tables can produce events for this case_id

        # Build per-table event mappings
        activity_tables: List[Dict[str, Any]] = []
        for e in activity_table_entries:
            full_table = e["full_table"]
            ts_cols = e["ts_cols"]

            # Use LLM suggested_activity_events if available
            desc = desc_map.get(full_table, {})
            llm_events = desc.get("suggested_activity_events") or []
            llm_ts_map = {
                ev["timestamp_column"]: ev["activity_name"]
                for ev in llm_events
                if ev.get("timestamp_column") and ev.get("activity_name")
            }

            events = []
            for ts_col in ts_cols:
                label = llm_ts_map.get(ts_col) or _activity_label(ts_col, full_table)
                events.append({
                    "activity": label,
                    "timestamp_column": ts_col,
                    "source": "llm" if ts_col in llm_ts_map else "heuristic",
                })

            activity_tables.append({
                "table": full_table,
                "timestamp_columns": ts_cols,
                "events": events,
            })

        # Confidence scoring
        confidence = 0.5
        notes: List[str] = []

        if anchor_table:
            confidence += 0.2
            notes.append(f"Anchor (master) table found: {anchor_table}")
        else:
            notes.append("No anchor table found — column may be a surrogate key")

        # Boost if coverage is high relative to total tables
        coverage_ratio = coverage / max(len(tables), 1)
        if coverage_ratio >= 0.3:
            confidence += 0.2
            notes.append(f"High cross-table coverage: {coverage}/{len(tables)} tables")
        elif coverage_ratio >= 0.1:
            confidence += 0.1

        llm_enriched = sum(
            1 for at in activity_tables
            if any(ev["source"] == "llm" for ev in at["events"])
        )
        if llm_enriched > 0:
            confidence += 0.05
            notes.append(f"LLM enriched {llm_enriched} activity table(s)")

        notes.append(
            f"{col_name} appears in {coverage} tables, "
            f"{len(activity_table_entries)} with timestamps"
        )

        perspective_id, perspective_label = _perspective_meta(col_name)

        candidates.append({
            "perspective_id": perspective_id,
            "label": perspective_label,
            "case_id_column": col_name,
            "anchor_table": anchor_table,
            "coverage": coverage,
            "activity_table_count": len(activity_table_entries),
            "activity_tables": activity_tables,
            "confidence": round(min(1.0, confidence), 3),
            "notes": notes,
        })

    # Sort by coverage descending, then confidence
    candidates.sort(key=lambda x: (x["coverage"], x["confidence"]), reverse=True)

    logger.info(
        "Detected %d process perspectives from %d tables", len(candidates), len(tables)
    )
    return candidates
