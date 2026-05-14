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

# ID suffixes stripped when normalising column names for grouping
_NORM_SUFFIXES = ("nummer", "number", "num", "nr", "_id", "id", "_no", "no")


def _normalize_col(name: str) -> str:
    """
    Normalise a column name for case-insensitive, suffix-tolerant grouping.

    Examples that all map to "projekt":
        projektnr, Projektnr, PROJEKTNR → projekt
        projektnummer                   → projekt
        projekt                         → projekt
    """
    s = name.lower().strip()
    for suf in _NORM_SUFFIXES:
        if s.endswith(suf) and len(s) > len(suf):
            s = s[: -len(suf)]
            break
    return s.rstrip("_")

# ─── Heuristics ───────────────────────────────────────────────────────────────

# Column names that are strong case-ID candidates.
# Two strategies:
#   1. Domain word + ID suffix  (e.g. projektnr, kundennr, auftragsnr)
#   2. Short ERP abbreviations that end in "nr" or "id" (e.g. adnr, montnr, filialnr)
_CASE_ID_PATTERNS = re.compile(
    r"("
    # Domain-word prefixes (long form, German + English)
    r"(projekt|project|auftrag|order|kunden?|customer|client|"
    r"liefer|vendor|supplier|mitarbeiter|employee|personal|"
    r"rechnung|invoice|bestellung|purchase|fall|case|vorgang|process|"
    r"mandant|filial|ad|mont|artikel|maschine|anlage|kostenstelle|"
    r"lfd|extern|nummer)"
    r".*(nr|id|_id|num|number|no)$"
    r"|"
    # Bare abbreviations without underscore: sfid, kinchiid, rnummer, etc.
    r"^[a-z]{1,8}(nr|id|nummer)$"
    r"|"
    # ERP-style 2-6 letter prefix + underscore + ID/NR suffix
    # Covers Firebird-style columns: ORD_ID, EMP_ID, ORC_ID, ADA_ID, CIN_ID …
    r"^[A-Za-z]{2,6}_(ID|NR|NO|NUM|NUMBER)$"
    r")",
    re.I,
)

# Minimum number of tables a column must appear in to be a perspective candidate
_MIN_COVERAGE = 3

# Timestamp column types (PostgreSQL long-form names + Firebird native names)
_TIMESTAMP_TYPES = {
    "timestamp without time zone",
    "timestamp with time zone",
    "date",
    "timestamptz",
    "timestamp",   # Firebird native name (type 35)
    "time",        # Firebird TIME type (type 13)
}

# Column names whose timestamps are semantically wrong for process mining
# (biographical dates, reminder-block flags, etc.)
_BAD_TS_NAMES = re.compile(
    r"(geburtstag|birthday|geburt|birth|todestag|death|mahnsperre|kuendigung)",
    re.I,
)

# Minimum fraction of non-NULL values required for a timestamp column to be
# considered a valid event source when data-level validation is enabled.
_MIN_TS_FILL_RATIO = 0.10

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
    # ─── German / English domain-word patterns ────────────────────────────────
    (re.compile(r"projekt|project",               re.I), "project",      "Project Process"),
    (re.compile(r"auftrag|order",                 re.I), "order",        "Order Process"),
    (re.compile(r"kunden?|customer|client",       re.I), "customer",     "Customer Process"),
    (re.compile(r"liefer|vendor|supplier",        re.I), "vendor",       "Vendor / Supplier Process"),
    (re.compile(r"mitarbeiter|employee|personal", re.I), "employee",     "Employee Process"),
    (re.compile(r"rechnung|invoice",              re.I), "invoice",      "Invoice Process"),
    (re.compile(r"^rnummer$",                     re.I), "invoice",      "Invoice / Reference Number Process"),
    (re.compile(r"bestellung|purchase",           re.I), "purchase",     "Purchase Process"),
    (re.compile(r"mandant",                       re.I), "client",       "Client / Mandant Process"),
    (re.compile(r"filial",                        re.I), "branch",       "Branch / Filiale Process"),
    (re.compile(r"artikel|materi",                re.I), "material",     "Material / Article Process"),
    (re.compile(r"maschine|anlage",               re.I), "asset",        "Machine / Asset Process"),
    (re.compile(r"kostenstelle",                  re.I), "cost_center",  "Cost Centre Process"),
    (re.compile(r"^lfdnr$|^lfd",                  re.I), "sequence",    "Sequential Record Process"),
    (re.compile(r"^adnr$",                        re.I), "address",     "Address Process"),
    (re.compile(r"^montnr$",                      re.I), "month",       "Monthly Record Process"),
    (re.compile(r"vorgang|process|fall|case",     re.I), "case",        "Generic Case Process"),
    # ─── Firebird ERP 3-letter table-prefix columns (e.g. ORD_ID, EMP_ID) ───
    (re.compile(r"^ord_",                         re.I), "order",       "Order Process"),
    (re.compile(r"^emp_",                         re.I), "employee",    "Employee Process"),
    (re.compile(r"^ada_",                         re.I), "address",     "Address / Contact Process"),
    (re.compile(r"^cin_",                         re.I), "invoice",     "Customer Invoice Process"),
    (re.compile(r"^orc_",                         re.I), "order_calc",  "Order Calculation Process"),
    (re.compile(r"^avt_",                         re.I), "activity",    "Work Activity Process"),
    (re.compile(r"^tem_",                         re.I), "time_entry",  "Time Entry Process"),
    (re.compile(r"^tir_",                         re.I), "time_record", "Time Record Process"),
    # ─── Common ERP 3-letter abbreviations ───────────────────────────────────
    (re.compile(r"^usr_",                         re.I), "user",        "User / Operator Process"),
    (re.compile(r"^prj_",                         re.I), "project",     "Project Process"),
    (re.compile(r"^sup_",                         re.I), "supplier",    "Supplier Process"),
    (re.compile(r"^cus_",                         re.I), "customer",    "Customer Process"),
    (re.compile(r"^doc_",                         re.I), "document",    "Document Process"),
    (re.compile(r"^job_",                         re.I), "job",         "Job / Task Process"),
    (re.compile(r"^mat_",                         re.I), "material",    "Material Process"),
    (re.compile(r"^dep_",                         re.I), "department",  "Department Process"),
    (re.compile(r"^sin_",                         re.I), "srv_invoice", "Service Invoice Process"),
    # ─── German ERP column names (konzschaefer and similar PG databases) ─────
    (re.compile(r"^konto",                        re.I), "account",     "Account / Ledger Process"),
    (re.compile(r"^bestell",                      re.I), "purchase",    "Purchase Order Process"),
    (re.compile(r"^objekt",                       re.I), "object",      "Object / Property Process"),
    (re.compile(r"^auszug",                       re.I), "statement",   "Account Statement Process"),
    (re.compile(r"^dokument",                     re.I), "document",    "Document Process"),
    (re.compile(r"^seriennumm",                   re.I), "serial",      "Serial Number Process"),
    (re.compile(r"^datei",                        re.I), "file",        "File / Document Process"),
    (re.compile(r"^text$",                        re.I), "description", "Description / Text Process"),
    (re.compile(r"^art$",                         re.I), "article",     "Article / Item Process"),
    # GUID / UUID — must come before suffix stripping would mangle "guid" → "gu"
    (re.compile(r"^guid$|uuid",                   re.I), "guid",        "System Record Process"),
    # ─── Application-specific abbreviations ──────────────────────────────────
    (re.compile(r"kinchi",                        re.I), "kinchi_ref",  "Job Reference Process"),
    (re.compile(r"^sf(id|nr)?$",                  re.I), "service_file","Service File Process"),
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
    # Smart fallback: strip ID suffixes and ERP prefixes, then title-case
    s = col_name.strip()
    for suf in ("_id", "_nr", "_no", "_num", "_number", "id", "nr", "no", "num"):
        if s.lower().endswith(suf) and len(s) > len(suf) + 1:
            s = s[: -len(suf)]
            break
    # Strip leading ERP-style 2-4 letter prefix (e.g. "ORD_" → "")
    s = re.sub(r"^[A-Za-z]{2,4}_", "", s)
    label_word = s.replace("_", " ").strip().title() or col_name.title()
    pid = label_word.lower().replace(" ", "_") or "unknown"
    return pid, f"{label_word} Process"


# ─── Shared helper: build event list from timestamp columns ───────────────────

def _fetch_ts_fill(
    cur, full_table: str, ts_cols: List[str]
) -> Dict[str, float]:
    """Return {col: fill_ratio (0.0–1.0)} for each timestamp column."""
    if "." in full_table:
        schema, table = full_table.split(".", 1)
    else:
        schema, table = "public", full_table
    fills: Dict[str, float] = {}
    for col in ts_cols:
        try:
            cur.execute(
                f'SELECT COUNT("{col}"), COUNT(*) FROM "{schema}"."{table}"'
            )
            non_null, total = cur.fetchone()
            fills[col] = (non_null / total) if total else 0.0
        except Exception:
            fills[col] = 0.0
    return fills


def _build_activity_table_entry(
    full_table: str,
    actual_col: str,
    ts_cols: List[str],
    desc_map: Dict[str, Any],
    ts_fills: Optional[Dict[str, float]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Build a single activity_tables entry with LLM-enriched event labels.

    When *ts_fills* is provided (data-level validation enabled), timestamp
    columns whose fill ratio is below _MIN_TS_FILL_RATIO are dropped, and
    columns matching _BAD_TS_NAMES (geburtstag, mahnsperre, kuendigung …)
    are dropped unconditionally.  Returns None if no viable events remain.
    """
    desc = desc_map.get(full_table, {})
    llm_events = desc.get("suggested_activity_events") or []
    llm_ts_map = {
        ev["timestamp_column"]: ev["activity_name"]
        for ev in llm_events
        if ev.get("timestamp_column") and ev.get("activity_name")
    }

    events = []
    kept_ts_cols: List[str] = []
    for ts_col in ts_cols:
        # Always drop semantically wrong names
        if _BAD_TS_NAMES.search(ts_col):
            continue
        # When fill data is available, drop low-fill columns
        if ts_fills is not None:
            fill = ts_fills.get(ts_col, 0.0)
            if fill < _MIN_TS_FILL_RATIO:
                continue
        label = llm_ts_map.get(ts_col) or _activity_label(ts_col, full_table)
        event = {
            "activity": label,
            "timestamp_column": ts_col,
            "source": "llm" if ts_col in llm_ts_map else "heuristic",
        }
        if ts_fills is not None:
            event["fill_ratio"] = round(ts_fills.get(ts_col, 0.0), 3)
        events.append(event)
        kept_ts_cols.append(ts_col)

    if not events:
        return None

    return {
        "table": full_table,
        "case_id_column": actual_col,
        "timestamp_columns": kept_ts_cols,
        "events": events,
    }


# ─── FK-based perspective detection ───────────────────────────────────────────

def _detect_fk_perspectives(
    tables: List[Dict[str, Any]],
    desc_map: Dict[str, Any],
    relationships: Dict[str, Any],
    min_child_tables: int = 2,
    fill_map: Optional[Dict[str, Dict[str, float]]] = None,
) -> List[Dict[str, Any]]:
    """
    Derive perspectives from declared FK constraints.

    Algorithm
    ---------
    1. Build reverse FK index: for each (anchor_table, pk_col) pair, collect
       all child tables that reference it via declared FK.
    2. For each anchor + pk_col that matches an ID pattern, child tables with
       timestamp columns become activity tables.
    3. case_id_column in each activity table is resolved as:
         a. Use case_col directly if the child table has that column (most
            reliable — ERP schemas typically share column names across FK).
         b. Fall back to the FK from_column only if case_col is absent.
       NOTE: relationships.py may generate cross-product edges for composite
       FKs (from_column is unreliable when multiple cols share a constraint).
       Strategy (a) avoids that issue entirely.
    4. A perspective is emitted only when at least min_child_tables activity
       tables are found.
    """
    # Build table metadata: full_name → {pk, col_names, ts_cols}
    table_meta: Dict[str, Dict] = {}
    for t in tables:
        full = f"{t['schema']}.{t['table']}"
        pk_set = set(t.get("primary_key") or [])
        cols_meta = t.get("columns_meta") or []
        col_names = {c["name"] for c in cols_meta}
        ts_cols = [c["name"] for c in cols_meta if _is_timestamp_col(c)]
        table_meta[full] = {"pk": pk_set, "col_names": col_names, "ts_cols": ts_cols}

    # Reverse FK index: (to_table, to_column) → set of from_tables
    # We only need to know WHICH child tables reference each anchor column,
    # not the exact from_column (which is unreliable for composite FKs).
    fk_children: Dict[tuple, set] = defaultdict(set)
    for edge in relationships.get("edges", []):
        if edge.get("type") != "declared_fk":
            continue
        fk_children[(edge["to_table"], edge["to_column"])].add(edge["from_table"])

    candidates: List[Dict[str, Any]] = []

    # Group FK-referenced columns by anchor table
    anchor_cols: Dict[str, List[str]] = defaultdict(list)
    for (to_table, to_col) in fk_children:
        anchor_cols[to_table].append(to_col)

    for anchor_table, pk_cols in anchor_cols.items():
        if anchor_table not in table_meta:
            continue
        anchor_pk = table_meta[anchor_table]["pk"]

        for case_col in pk_cols:
            if case_col not in anchor_pk:
                continue
            if not _CASE_ID_PATTERNS.search(case_col):
                continue

            child_tables = fk_children[(anchor_table, case_col)]
            activity_tables: List[Dict[str, Any]] = []

            for child_table in child_tables:
                meta = table_meta.get(child_table)
                if not meta or not meta["ts_cols"]:
                    continue

                # Resolve the case_id_column in this child table.
                # Prefer the same column name (reliable), fall back to first
                # declared FK from_column (unreliable for composite FKs).
                if case_col in meta["col_names"]:
                    actual_col = case_col
                else:
                    # Find the from_column for this specific child → anchor edge
                    fallback = next(
                        (e["from_column"] for e in relationships.get("edges", [])
                         if e.get("type") == "declared_fk"
                         and e["to_table"] == anchor_table
                         and e["to_column"] == case_col
                         and e["from_table"] == child_table),
                        None,
                    )
                    if fallback is None:
                        continue
                    actual_col = fallback

                entry = _build_activity_table_entry(
                    child_table,
                    actual_col,
                    meta["ts_cols"],
                    desc_map,
                    ts_fills=(fill_map.get(child_table) if fill_map else None),
                )
                if entry is not None:
                    activity_tables.append(entry)

            if len(activity_tables) < min_child_tables:
                continue

            perspective_id, label = _perspective_meta(case_col)
            n_children = len(child_tables)

            candidates.append({
                "perspective_id": f"fk_{perspective_id}",
                "label": label,
                "case_id_column": case_col,
                "anchor_table": anchor_table,
                "coverage": n_children + 1,
                "activity_table_count": len(activity_tables),
                "activity_tables": activity_tables,
                "confidence": 0.95,
                "notes": [
                    f"FK-based: {n_children} tables have declared FK → {anchor_table}.{case_col}",
                    "Derived from declared FK constraints — high confidence",
                ],
                "_detection_method": "fk",
            })

    return candidates


# ─── Public API ───────────────────────────────────────────────────────────────

def detect_perspectives(
    tables: List[Dict[str, Any]],
    descriptions: Optional[List[Dict[str, Any]]] = None,
    min_coverage: int = _MIN_COVERAGE,
    relationships: Optional[Dict[str, Any]] = None,
    conn: Any = None,
) -> List[Dict[str, Any]]:
    """
    Detect candidate process perspectives from the introspected schema.

    Args:
        tables:        Output of schema.introspect_schema().
        descriptions:  Optional LLM table descriptions to enrich activity labels.
        min_coverage:  Minimum number of tables a column must appear in
                       (column-name strategy only).
        relationships: Optional output of relationships.infer_relationships()
                       (mode='declared_only' recommended).  When provided,
                       FK-based detection runs first and overrides column-name
                       detection for the same case_id_column.  FK-based
                       perspectives are more accurate because they follow
                       actual DB constraints rather than name similarity.

    Returns:
        List of perspective dicts sorted by activity_table_count desc:
        {
          perspective_id, label, case_id_column,
          anchor_table, coverage, activity_table_count,
          activity_tables: [{table, case_id_column, timestamp_columns,
                             events: [{activity, timestamp_column, source}]}],
          confidence, notes, _detection_method ('fk' | 'column')
        }
    """
    desc_map: Dict[str, Dict[str, Any]] = {}
    if descriptions:
        for d in descriptions:
            key = d.get("_table", "")
            if key:
                desc_map[key] = d

    # ── Pre-compute timestamp fill ratios per table (data-level validation) ──
    fill_map: Optional[Dict[str, Dict[str, float]]] = None
    if conn is not None:
        fill_map = {}
        cur = conn.cursor()
        try:
            for t in tables:
                full = f"{t.get('schema', 'public')}.{t.get('table', '')}"
                cols_meta = t.get("columns_meta") or []
                ts_cols = [c["name"] for c in cols_meta if _is_timestamp_col(c)]
                if ts_cols:
                    fill_map[full] = _fetch_ts_fill(cur, full, ts_cols)
        finally:
            cur.close()
        logger.info(
            "Pre-computed timestamp fill ratios for %d tables", len(fill_map)
        )

    # ── Column-name based detection ────────────────────────────────────────────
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
            norm = _normalize_col(col)
            col_index[norm].append({
                "full_table": full,
                "actual_col": col,
                "is_pk": col in pk_set,
                "ts_cols": ts_cols,
                "has_timestamps": len(ts_cols) > 0,
            })

    column_candidates: List[Dict[str, Any]] = []

    for col_name, entries in col_index.items():
        actual_names = [e["actual_col"] for e in entries]
        if not any(_CASE_ID_PATTERNS.search(n) for n in actual_names):
            continue

        coverage = len(entries)
        if coverage < min_coverage:
            continue

        from collections import Counter
        canonical_col = Counter(actual_names).most_common(1)[0][0]

        anchor_tables = [e["full_table"] for e in entries if e["is_pk"]]
        anchor_table = anchor_tables[0] if anchor_tables else None

        activity_table_entries = [
            e for e in entries if not e["is_pk"] and e["has_timestamps"]
        ]
        if not activity_table_entries:
            activity_table_entries = [
                e for e in entries if e["is_pk"] and e["has_timestamps"]
            ]
        if not activity_table_entries:
            continue

        activity_tables: List[Dict[str, Any]] = []
        for e in activity_table_entries:
            entry = _build_activity_table_entry(
                e["full_table"],
                e["actual_col"],
                e["ts_cols"],
                desc_map,
                ts_fills=(fill_map.get(e["full_table"]) if fill_map else None),
            )
            if entry is not None:
                activity_tables.append(entry)

        # After validation, some tables may have lost all events; skip if empty
        if not activity_tables:
            continue

        confidence = 0.5
        notes: List[str] = []

        if anchor_table:
            confidence += 0.2
            notes.append(f"Anchor (master) table found: {anchor_table}")
        else:
            notes.append("No anchor table found — column may be a surrogate key")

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
            f"{canonical_col} appears in {coverage} tables, "
            f"{len(activity_table_entries)} with timestamps"
        )

        perspective_id, perspective_label = _perspective_meta(canonical_col)

        column_candidates.append({
            "perspective_id": perspective_id,
            "label": perspective_label,
            "case_id_column": canonical_col,
            "anchor_table": anchor_table,
            "coverage": coverage,
            "activity_table_count": len(activity_table_entries),
            "activity_tables": activity_tables,
            "confidence": round(min(1.0, confidence), 3),
            "notes": notes,
            "_detection_method": "column",
        })

    # ── FK-based detection (overrides column-based for same case_id_column) ───
    if relationships:
        fk_candidates = _detect_fk_perspectives(
            tables, desc_map, relationships, fill_map=fill_map
        )

        # Merge: FK-based wins for same case_id_column because it's more precise.
        # Column-based perspectives with no FK equivalent are kept as-is.
        merged: Dict[str, Dict] = {p["case_id_column"]: p for p in column_candidates}
        fk_count = 0
        for p in fk_candidates:
            merged[p["case_id_column"]] = p
            fk_count += 1

        candidates = sorted(
            merged.values(),
            key=lambda x: (x["activity_table_count"], x["confidence"]),
            reverse=True,
        )
        logger.info(
            "Detected %d perspectives: %d FK-based, %d column-based (from %d tables)",
            len(candidates), fk_count, len(column_candidates) - fk_count, len(tables),
        )
    else:
        candidates = sorted(
            column_candidates,
            key=lambda x: (x["coverage"], x["confidence"]),
            reverse=True,
        )
        logger.info(
            "Detected %d process perspectives from %d tables", len(candidates), len(tables)
        )

    return candidates
