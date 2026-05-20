"""
/chat/v2 — tool-calling pipeline with two-stage fallback.

Primary path  (model supports tool calling):
  1. Send question + tool schemas → model emits tool_call(s).
  2. Execute each tool (execute_sql_safe against PostgreSQL).
  3. Feed results back → model streams formatted answer.

Fallback path (model ignores tools or raises on tool params):
  1. Prompt model to write SQL only → parse ```sql block.
  2. Execute SQL via execute_sql_safe.
  3. Prompt model to format real rows → stream answer.

SSE events emitted to frontend:
  data: {"type": "sql",   "sql": "SELECT ..."}        ← SQL about to run
  data: {"type": "token", "content": "..."}            ← streaming token
  data: {"type": "done",  "response_type": "...",
          "content": "...", "data": [...],
          "visualization_spec": {...}}                 ← final parsed result
  data: {"type": "error", "content": "..."}
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import traceback
from typing import Any, Dict, List, Optional

import ollama
from loguru import logger
from ollama import AsyncClient
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.db.artifacts import latest_artifact
from app.db.query import execute_sql_safe, execute_sql_safe_firebird
from app.analytics import report_bundle as _report_bundle
from app.pm import pm_handcrafted as _pm_handcrafted

router = APIRouter(prefix="/chat", tags=["chat"])

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")
OLLAMA_HOST  = os.getenv("OLLAMA_HOST", "")

# Performance tuning passed with every Ollama request.
# - num_ctx 16384: full PG schema (60 tables × 20 cols) + BI snapshot + PM
#   reference + system prompt can hit ~9k tokens; 8192 caused mid-prompt
#   truncation which made the model hallucinate non-existent tables. 16384
#   gives comfortable headroom on the H100 (model+kv stays well under VRAM).
# - num_predict 1024: caps runaway responses; chat answers are usually shorter.
# - temperature 0: deterministic, matches the TEMPERATURE=0 env hint in compose.
# - keep_alive 30m: keeps the model resident in VRAM between requests so the
#   first call after idle doesn't pay the reload cost.
_OLLAMA_OPTIONS: Dict[str, Any] = {
    "num_ctx":     16384,
    "num_predict": 1024,
    "temperature": 0,
}
_KEEP_ALIVE = "30m"


# ─── Pydantic models ──────────────────────────────────────────────────────────

class ChatV2Request(BaseModel):
    question: str
    ollama_model: Optional[str] = None
    language: Optional[str] = "de"  # "de" | "en"
    # Perspective + filter context from the Overview page. When a perspective
    # is set we inject a compact BI snapshot into the prompt so PM-shaped
    # questions (top activities, waiting times, case duration, variants,
    # rework) are answered without a SQL roundtrip.
    perspective_id: Optional[str] = None
    # Software partner from the Overview filter. Scopes artifact lookups to
    # the partner's introspect.json so the model sees the schema of the DB
    # that execute_sql_safe will actually hit. Without this the chatbot would
    # pick whichever partner had the most recent introspect run, leading to
    # cross-partner schema bleed (e.g. K&S session getting Ahrenfeld's
    # Firebird tables).
    partner_type: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class StructuredResponse(BaseModel):
    type: str
    content: str
    data: Optional[Any] = None
    visualization_spec: Optional[Dict[str, Any]] = None


# ─── Tool definitions ─────────────────────────────────────────────────────────

def _build_tools(partner: Optional[str]) -> list:
    """Return the tool list, adapting the description for Firebird when Ahrenfeld is active."""
    is_fb = _is_Ahrenfeld(partner)
    db_label = "Firebird" if is_fb else "PostgreSQL"
    sql_label = "Firebird SELECT statement (use SELECT FIRST N instead of LIMIT N)" if is_fb else "A valid PostgreSQL SELECT statement."
    return [
        {
            "type": "function",
            "function": {
                "name": "execute_sql_safe",
                "description": (
                    f"Execute a read-only SQL SELECT query against the connected {db_label} database. "
                    "Use this for ANY question that requires actual data: counts, sums, averages, "
                    "lists, lookups, trends, rankings, or any BI metric. "
                    "Never guess numbers — always query the database."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sql": {
                            "type": "string",
                            "description": sql_label,
                        },
                        "max_rows": {
                            "type": "integer",
                            "description": "Maximum rows to return (default 500, max 1000).",
                            "default": 500,
                        },
                    },
                    "required": ["sql"],
                },
            },
        }
    ]


def _is_Ahrenfeld(partner: Optional[str]) -> bool:
    return bool(partner) and partner.lower().strip() in ("Ahrenfeld",)


def _firebird_sql_note() -> str:
    """Extra SQL syntax rules injected into system prompts when Ahrenfeld (Firebird) is active."""
    return """
## IMPORTANT — Firebird SQL Syntax (this database is Firebird, NOT PostgreSQL)

You MUST use Firebird-compatible SQL.  Key differences from PostgreSQL:

- Row limiting:  SELECT FIRST 10 col FROM table   (NOT `LIMIT 10`)
- No ILIKE:      use UPPER(col) LIKE UPPER('%val%') for case-insensitive search
- No :: casts:   use CAST(col AS INTEGER) (not col::integer)
- Current time:  CURRENT_TIMESTAMP  (not NOW())
- String concat: col1 || col2  (same as PostgreSQL — OK)
- Identifiers:   use double-quotes for names with special characters: "MY TABLE"
- Subquery alias: every derived table MUST have an alias — e.g. SELECT * FROM (SELECT ...) sub
- No RETURNING clause; no CTEs with WITH ... AS (...) in older Firebird versions — prefer subqueries.

Always write SELECT FIRST N at the start, not at the end.
""".strip()


# ─── PM algorithm knowledge (injected when a pm_ perspective is active) ──────

_PM_ALGORITHM_KNOWLEDGE = """
## Process Mining — Heuristics Miner Reference

The process mining graphs on this platform are built with **pm4py's Heuristics Miner**.

### Key concepts

**Heuristics Net**
A directed graph where nodes are activities and edges (arcs) represent causal
dependencies between them. Unlike DFG, the heuristics miner filters out noise
by only keeping statistically significant dependencies.

**Dependency Threshold** (default varies by process: 0.3 – 0.5)
Controls how strong a causal dependency must be before an arc is drawn.
Formula: dep(A→B) = (|A→B| − |B→A|) / (|A→B| + |B→A| + 1)
  - Value range: −1.0 to +1.0
  - A value of 0.5 means A directly preceded B at least 3× more often than
    B preceded A (rough rule of thumb).
  - Higher threshold → fewer, cleaner arcs (stricter filtering).
  - Lower threshold → more arcs shown, including weaker dependencies.
  - The 7 Reiter & Vogt Bau process perspectives use:
    * Financial processes (AR Invoice, Supplier Payment): 0.5
    * Operational processes (Project Delivery, Workforce, Procurement): 0.3
    * Sales (Quote-to-Order): 0.4
    * Staged Billing: 0.3

**Arc weight / frequency number**
The number printed on an arc = number of times activity A was *directly*
followed by activity B across all cases in the event log.

**Activity count in node label**
"Invoice Created (2074)" means the activity "Invoice Created" appeared in
2,074 events across all cases.

**Start node (green circle)**
Entry point of the process — the heuristics miner detected these activities
most often as the first event in a case.

**End node (orange/yellow circle)**
Exit point — these activities most often close a case.

**Loops in the graph**
A self-loop (arc from A back to A) or cycle (A→B→A) indicates rework —
the same activity repeats within a single case.

**min_act_count and min_dfg_occurrences**
Additional filters applied on this platform (both set to 2):
  - min_act_count: an activity must appear in ≥2 cases to be a node.
  - min_dfg_occurrences: a directly-follows edge must appear ≥2 times to be drawn.

### The 7 Reiter & Vogt Bau process perspectives

| Perspective ID        | Process Type   | Case ID       | Dep. Threshold |
|-----------------------|----------------|---------------|----------------|
| pm_ar_invoice         | Financial      | rnummer       | 0.5            |
| pm_project_delivery   | Operations     | objektnr      | 0.3            |
| pm_quote_to_order     | Sales          | dokumentnr    | 0.4            |
| pm_supplier_payment   | Financial      | ilfdnr        | 0.5            |
| pm_staged_billing     | Financial      | kundennr-obj  | 0.3            |
| pm_workforce          | HR/Operations  | mitarbeiter   | 0.3            |
| pm_procurement        | Supply Chain   | artikelnr     | 0.3            |

When answering questions about the graph (arc weights, node counts, dependency
threshold, what an arc means, why an activity is missing, what loops mean):
answer directly from the reference above and the perspective snapshot below —
do NOT run SQL for these structural graph questions.
""".strip()


# ─── Per-perspective SQL grounding ───────────────────────────────────────────
# Injected into every prompt when a PM perspective is active.
# Prevents the LLM from hallucinating table names (e.g. t_rechvorgang instead
# of t_rechnung) — especially pronounced when the query is in German.

_PM_CASE_SQL_GROUNDING: Dict[str, str] = {
    "pm_ar_invoice": """
## SQL Grounding — AR Invoice Lifecycle (pm_ar_invoice)

Event log — activities per case (case_id = rnummer), all from t_rechnung:
  'Invoice Created'    →  t_rechnung.datum        (always present)
  'Payment Received'   →  t_rechnung.lastpaydate   (NULL or '1900-01-01' if not yet paid)

Key columns for payment status:
  offen    : 'T' = invoice is open/unpaid, 'F' = closed/paid  ← USE THIS for open invoice queries
  gezahlt  : amount paid so far (numeric)
  betrag   : total invoice amount (numeric)
  lastpaydate : date of last payment — CAUTION: '1900-01-01' is a sentinel for "not paid yet",
               NOT an actual payment date. To filter for truly unpaid: offen = 'T'
               NOT lastpaydate IS NULL (misses the 1900-01-01 sentinel rows)

CORRECT query for open/unpaid invoices:
  SELECT * FROM t_rechnung WHERE offen = 'T'          -- open invoices
WRONG query (misses sentinel rows):
  SELECT * FROM t_rechnung WHERE lastpaydate IS NULL   -- DO NOT USE for open invoice counts

NEVER use t_rechvorgang for lifecycle timing — it holds line-item details only.
NEVER use faellig as end date — it is a planned due date, not actual payment.
DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).
Base filter: datum IS NOT NULL AND datum > '2017-01-01'

── Waiting time / activity transitions (LEAD window function) ──
  WITH events AS (
      SELECT rnummer, datum,        'Invoice Created'  AS activity FROM t_rechnung
      WHERE  datum IS NOT NULL AND datum > '2017-01-01'
      UNION ALL
      SELECT rnummer, lastpaydate,  'Payment Received' AS activity FROM t_rechnung
      WHERE  lastpaydate IS NOT NULL AND datum > '2017-01-01'
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY rnummer ORDER BY datum) AS next_activity,
             LEAD(datum)    OVER (PARTITION BY rnummer ORDER BY datum) AS next_ts,
             datum AS ts
      FROM   events
  )
  SELECT activity, next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1) AS avg_wait_days,
         MAX(next_ts - ts)                     AS max_wait_days,
         COUNT(*)                              AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL AND (next_ts - ts) BETWEEN 0 AND 3650
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC;

── Long-running invoices (duration > 2× average) ──
  WITH avg_dur AS (
      SELECT AVG(lastpaydate - datum) AS a FROM t_rechnung
      WHERE  datum IS NOT NULL AND lastpaydate IS NOT NULL AND datum > '2017-01-01'
  )
  SELECT r.rnummer, r.datum AS start_date, r.lastpaydate AS end_date,
         (r.lastpaydate - r.datum) AS duration_days
  FROM   t_rechnung r, avg_dur
  WHERE  r.datum IS NOT NULL AND r.lastpaydate IS NOT NULL
    AND  r.datum > '2017-01-01'
    AND  (r.lastpaydate - r.datum) > 2 * avg_dur.a
  ORDER  BY duration_days DESC LIMIT 20;
""".strip(),

    "pm_supplier_payment": """
## SQL Grounding — Supplier Payment / AP Lifecycle (pm_supplier_payment)

Event log — activities per case (case_id = ilfdnr), all from t_verbindl:
  'Invoice Received'  →  t_verbindl.eingangsdatum  (Supplier invoice arrival date)
  'Invoice Paid'      →  t_verbindl.zahldatum       (NULL if still open)

DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).
Base filter: eingangsdatum IS NOT NULL AND eingangsdatum > '2020-01-01'

── Waiting time / activity transitions (LEAD window function) ──
  WITH events AS (
      SELECT ilfdnr, eingangsdatum, 'Invoice Received' AS activity FROM t_verbindl
      WHERE  eingangsdatum IS NOT NULL AND eingangsdatum > '2020-01-01'
      UNION ALL
      SELECT ilfdnr, zahldatum,     'Invoice Paid'     AS activity FROM t_verbindl
      WHERE  zahldatum IS NOT NULL AND eingangsdatum > '2020-01-01'
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY ilfdnr ORDER BY eingangsdatum) AS next_activity,
             LEAD(eingangsdatum) OVER (PARTITION BY ilfdnr ORDER BY eingangsdatum) AS next_ts,
             eingangsdatum AS ts
      FROM   events
  )
  SELECT activity, next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1) AS avg_wait_days,
         MAX(next_ts - ts)                     AS max_wait_days,
         COUNT(*)                              AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL AND (next_ts - ts) BETWEEN 0 AND 3650
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC;
""".strip(),

    "pm_project_delivery": """
## SQL Grounding — Project Delivery (pm_project_delivery)

Event log — one activity row per event, all sharing case_id = objektnr:
  'Document Created'  →  t_dokumente.datum       (case: objektnr)
  'Work Started'      →  t_lohnvorgang.baustart   (case: objektnr)
  'Work Completed'    →  t_lohnvorgang.bauende     (case: objektnr)
  'Invoice Created'   →  t_rechnung.datum          (case: t_rechnung.objektnr)
  'Invoice Paid'      →  t_rechnung.lastpaydate    (case: t_rechnung.objektnr)

Case ID: objektnr   Base filter: datum > '2020-01-01' (or baustart/bauende IS NOT NULL)
DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).

── Waiting time between activities (LEAD window function) ──
For ANY question about waiting time, bottlenecks, or which transition is slowest,
build the event log with UNION ALL and use LEAD() to get the next event per case.

Example — average waiting days per activity transition:
  WITH events AS (
      SELECT objektnr, datum           AS ts, 'Document Created' AS activity
      FROM   t_dokumente
      WHERE  datum IS NOT NULL AND datum > '2020-01-01'
      UNION ALL
      SELECT objektnr, baustart,             'Work Started'
      FROM   t_lohnvorgang
      WHERE  baustart IS NOT NULL
      UNION ALL
      SELECT objektnr, bauende,              'Work Completed'
      FROM   t_lohnvorgang
      WHERE  bauende IS NOT NULL
      UNION ALL
      SELECT r.objektnr, r.datum,            'Invoice Created'
      FROM   t_rechnung r
      WHERE  r.objektnr IS NOT NULL AND r.datum IS NOT NULL
      UNION ALL
      SELECT r.objektnr, r.lastpaydate,      'Invoice Paid'
      FROM   t_rechnung r
      WHERE  r.objektnr IS NOT NULL AND r.lastpaydate IS NOT NULL
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY objektnr ORDER BY ts) AS next_activity,
             LEAD(ts)       OVER (PARTITION BY objektnr ORDER BY ts) AS next_ts,
             ts
      FROM   events
  )
  SELECT activity,
         next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1)  AS avg_wait_days,
         MAX(next_ts - ts)                      AS max_wait_days,
         COUNT(*)                               AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL
    AND  (next_ts - ts) BETWEEN 0 AND 3650
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC
  LIMIT  15;
""".strip(),

    "pm_quote_to_order": """
## SQL Grounding — Quote-to-Order (pm_quote_to_order)

A QUOTE = row in t_dokumente WHERE datei = 4  (case_id = dokumentnr)
CONVERSION = a matching invoice exists in t_rechnung with same (kundennr, objektnr)
NOT CONVERTED = no such invoice exists

Event log activities per case (dokumentnr):
  'Quote Created'           →  t_dokumente.datum         (always present)
  'Quote Sent to Customer'  →  t_dokumente.druckdatum     (print/send date — NULL if not sent)
  'Execution Planned'       →  t_dokumente.ausfuehrung    (planned execution date — NULL if not yet)
  'Order Won — Invoice Raised' → MIN(t_rechnung.datum) WHERE kundennr+objektnr match
  'Quote Not Converted'     →  datum + 1 day (synthetic, when NO matching invoice exists)

DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).
Base filter: datei = 4 AND datum > '2020-01-01' AND datum < '2027-01-01'

── Conversion rate (quote → order) ──
CORRECT logic: a quote is converted when t_rechnung has a row with matching kundennr+objektnr.
Do NOT use datei column alone — that only counts document types, not conversions.

  WITH quotes AS (
      SELECT dokumentnr, kundennr, objektnr
      FROM   t_dokumente
      WHERE  datei = 4 AND datum > '2020-01-01' AND datum < '2027-01-01'
  ),
  converted AS (
      SELECT DISTINCT kundennr, objektnr FROM t_rechnung WHERE datum > '2018-01-01'
  )
  SELECT
      COUNT(*)                                                    AS total_quotes,
      COUNT(c.kundennr)                                           AS converted_to_order,
      COUNT(*) - COUNT(c.kundennr)                                AS not_converted,
      ROUND(COUNT(c.kundennr)::numeric / COUNT(*) * 100, 1)      AS conversion_rate_pct
  FROM quotes q
  LEFT JOIN converted c ON c.kundennr = q.kundennr AND c.objektnr = q.objektnr;

── Waiting time / activity transitions (LEAD window function) ──
  WITH events AS (
      SELECT dokumentnr, datum,        'Quote Created'            AS activity
      FROM   t_dokumente WHERE datei = 4 AND datum IS NOT NULL AND datum > '2020-01-01'
      UNION ALL
      SELECT dokumentnr, druckdatum,   'Quote Sent to Customer'   AS activity
      FROM   t_dokumente WHERE datei = 4 AND druckdatum IS NOT NULL AND datum > '2020-01-01'
      UNION ALL
      SELECT dokumentnr, ausfuehrung,  'Execution Planned'        AS activity
      FROM   t_dokumente WHERE datei = 4 AND ausfuehrung IS NOT NULL AND datum > '2020-01-01'
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY dokumentnr ORDER BY datum) AS next_activity,
             LEAD(datum)    OVER (PARTITION BY dokumentnr ORDER BY datum) AS next_ts,
             datum AS ts
      FROM   events
  )
  SELECT activity, next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1) AS avg_wait_days,
         MAX(next_ts - ts)                     AS max_wait_days,
         COUNT(*)                              AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL AND (next_ts - ts) BETWEEN 0 AND 3650
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC;
""".strip(),

    "pm_staged_billing": """
## SQL Grounding — Staged Billing (pm_staged_billing)

Event log — activities per case (case_id = kundennr||'-'||objektnr):
  Each row in t_rechnung WHERE typ IN ('A','S','R','X') represents one billing milestone.
  'Invoice Created'       →  t_rechnung.datum        per (kundennr, objektnr)
  'Payment Received'      →  t_rechnung.lastpaydate   per (kundennr, objektnr) — NULL if open

Case ID: CONCAT(kundennr, '-', objektnr)   Base filter: datum > '2017-01-01' AND objektnr IS NOT NULL
DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).

── Waiting time / activity transitions (LEAD window function) ──
  WITH events AS (
      SELECT CONCAT(kundennr::text, '-', objektnr::text) AS case_id,
             datum,        'Invoice Created'  AS activity
      FROM   t_rechnung
      WHERE  typ IN ('A','S','R','X') AND datum IS NOT NULL
        AND  objektnr IS NOT NULL AND datum > '2017-01-01'
      UNION ALL
      SELECT CONCAT(kundennr::text, '-', objektnr::text) AS case_id,
             lastpaydate,  'Payment Received' AS activity
      FROM   t_rechnung
      WHERE  typ IN ('A','S','R','X') AND lastpaydate IS NOT NULL
        AND  objektnr IS NOT NULL AND datum > '2017-01-01'
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY case_id ORDER BY datum) AS next_activity,
             LEAD(datum)    OVER (PARTITION BY case_id ORDER BY datum) AS next_ts,
             datum AS ts
      FROM   events
  )
  SELECT activity, next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1) AS avg_wait_days,
         MAX(next_ts - ts)                     AS max_wait_days,
         COUNT(*)                              AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL AND (next_ts - ts) BETWEEN 0 AND 3650
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC;
""".strip(),

    "pm_workforce": """
## SQL Grounding — Workforce Time Tracking (pm_workforce)

IMPORTANT: There is NO t_mitarbeiter table in this database.
All employee data lives exclusively in t_lohnvorgang.

t_lohnvorgang columns:
  mitarbeiter  — employee ID (INTEGER: values 1,2,3,4,5,7,14 — 7 employees total)
  objektnr     — project ID
  datum        — work date (includes future scheduled dates up to ~2046; use CURRENT_DATE filter for actual work)
  baustart     — work start timestamp (NULL if not yet started)
  bauende      — work end timestamp (NULL if not yet completed — but bauende IS NULL is NOT reliable for
                 "currently working": all started sessions also have bauende set in this dataset)
  lohnstunden      — hours worked (numeric)

CORRECT queries:
  Total distinct employees (all time):
    SELECT COUNT(DISTINCT mitarbeiter) FROM t_lohnvorgang
    → Returns 7 (IDs: 1, 2, 3, 4, 5, 7, 14)

  Employees active recently (last 90 days):
    SELECT COUNT(DISTINCT mitarbeiter) FROM t_lohnvorgang
    WHERE datum BETWEEN CURRENT_DATE - 90 AND CURRENT_DATE

  Hours per employee:
    SELECT mitarbeiter, SUM(lohnstunden) AS total_hours, COUNT(*) AS work_sessions
    FROM t_lohnvorgang WHERE lohnstunden IS NOT NULL
    GROUP BY mitarbeiter ORDER BY total_hours DESC

  Hours per project:
    SELECT objektnr, SUM(lohnstunden) AS total_hours, COUNT(DISTINCT mitarbeiter) AS n_employees
    FROM t_lohnvorgang WHERE lohnstunden IS NOT NULL
    GROUP BY objektnr ORDER BY total_hours DESC LIMIT 20

WRONG queries — do NOT use:
  SELECT ... FROM t_mitarbeiter                  ← table does not exist
  WHERE bauende IS NULL                          ← always returns 0 (all sessions have bauende set)
  WHERE datum > '2024-01-01'                     ← data starts 2025-01-02, misses nothing but confusing

Event log — activities per employee (case_id = mitarbeiter):
  'Work Started'    →  t_lohnvorgang.baustart   (Start of on-site work)
  'Work Completed'  →  t_lohnvorgang.bauende    (End of on-site work)

DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).

── Waiting time between Work Started → Work Completed per employee (LEAD) ──
  WITH events AS (
      SELECT mitarbeiter, baustart, 'Work Started'   AS activity FROM t_lohnvorgang
      WHERE  baustart IS NOT NULL
      UNION ALL
      SELECT mitarbeiter, bauende,  'Work Completed' AS activity FROM t_lohnvorgang
      WHERE  bauende IS NOT NULL
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY mitarbeiter ORDER BY baustart) AS next_activity,
             LEAD(baustart) OVER (PARTITION BY mitarbeiter ORDER BY baustart) AS next_ts,
             baustart AS ts
      FROM   events
  )
  SELECT activity, next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1) AS avg_wait_days,
         MAX(next_ts - ts)                     AS max_wait_days,
         COUNT(*)                              AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL AND (next_ts - ts) BETWEEN 0 AND 365
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC;
""".strip(),

    "pm_procurement": """
## SQL Grounding — Procurement (pm_procurement)

Event log — activities per material/article (case_id = artikelnr):
  'Goods Receipt'            →  t_lagervorgang.datum          (artikelnr, liefernr)
  'Supplier Invoice Received' →  t_verbindl.eingangsdatum      (join via liefernr)
  'Supplier Invoice Paid'    →  t_verbindl.zahldatum           (join via liefernr)

Join key: t_lagervorgang.liefernr = t_verbindl.liefernr (supplier ID)
DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).
Base filter: t_lagervorgang.datum > '2020-01-01'

── Waiting time / activity transitions (LEAD window function) ──
  WITH events AS (
      SELECT lv.artikelnr, lv.datum,            'Goods Receipt'             AS activity
      FROM   t_lagervorgang lv WHERE lv.datum IS NOT NULL AND lv.datum > '2020-01-01'
      UNION ALL
      SELECT lv.artikelnr, vb.eingangsdatum,    'Supplier Invoice Received'  AS activity
      FROM   t_lagervorgang lv
      JOIN   t_verbindl vb ON vb.liefernr = lv.liefernr
      WHERE  vb.eingangsdatum IS NOT NULL AND lv.datum > '2020-01-01'
      UNION ALL
      SELECT lv.artikelnr, vb.zahldatum,        'Supplier Invoice Paid'      AS activity
      FROM   t_lagervorgang lv
      JOIN   t_verbindl vb ON vb.liefernr = lv.liefernr
      WHERE  vb.zahldatum IS NOT NULL AND lv.datum > '2020-01-01'
  ),
  transitions AS (
      SELECT activity,
             LEAD(activity) OVER (PARTITION BY artikelnr ORDER BY datum) AS next_activity,
             LEAD(datum)    OVER (PARTITION BY artikelnr ORDER BY datum) AS next_ts,
             datum AS ts
      FROM   events
  )
  SELECT activity, next_activity,
         ROUND(AVG(next_ts - ts)::numeric, 1) AS avg_wait_days,
         MAX(next_ts - ts)                     AS max_wait_days,
         COUNT(*)                              AS n_transitions
  FROM   transitions
  WHERE  next_activity IS NOT NULL AND (next_ts - ts) BETWEEN 0 AND 3650
  GROUP  BY activity, next_activity
  ORDER  BY avg_wait_days DESC;
""".strip(),
}


def _pm_case_sql_grounding(perspective_id: Optional[str]) -> str:
    if not perspective_id:
        return ""
    return _PM_CASE_SQL_GROUNDING.get(perspective_id, "")


# ─── K&S always-on context ────────────────────────────────────────────────────
# Injected for every K&S chat regardless of which perspective (if any) is selected.
# Gives the LLM the full table→domain mapping so BI + PM questions work without
# requiring the user to pick the matching perspective first.

_KS_BI_DOMAIN_MAP = """
## K&S Database — BI Domain & Table Reference
For ANY question that needs actual data, call execute_sql_safe.
Use this map to identify the correct table for any domain.

FINANCE & LIQUIDITY (Finanzen & Liquidität)
  t_rechnung     — Customer invoices (AR)
                   rnummer=invoice_id, datum=invoice_date, lastpaydate=payment_date,
                   betrag=amount, gezahlt=amount_paid, kundennr=customer_id, objektnr=project_id
                   offen='T' = open/unpaid  |  offen='F' = closed/paid  ← USE FOR STATUS QUERIES
                   CAUTION: lastpaydate='1900-01-01' is a sentinel for "not paid" — not a real date.
                   CORRECT open invoice filter: WHERE offen = 'T'  (NOT lastpaydate IS NULL)
  t_verbindl     — Supplier invoices / Accounts Payable (AP)
                   ilfdnr=invoice_id, eingangsdatum=receipt_date, zahldatum=payment_date, betrag=amount

PROJECTS & DELIVERY (Projektlieferung)
  t_dokumente    — Project/job documents
                   objektnr=project_id, datum=created_date, ausfuehrung=planned_execution_date
  t_akte         — Project/case records

WORKFORCE & TIME TRACKING (Arbeitszeit-Erfassung)
  t_lohnvorgang  — ONLY employee table; work time logs per employee per project per day
                   mitarbeiter=employee_id (7 employees: IDs 1,2,3,4,5,7,14),
                   objektnr=project_id, datum=work_date, lohnstunden=hours_worked,
                   baustart=work_start, bauende=work_end
                   NOTE: t_mitarbeiter does NOT exist — all employee data is in t_lohnvorgang

SALES & QUOTES (Angebot bis Auftrag)
  t_dokumente WHERE datei = 4  — Customer quotes/offers
                   dokumentnr=quote_id, datum=quote_date, kundennr=customer_id
  t_kunden       — Customer master data (kundennr, name, ort=city)

PROCUREMENT & MATERIALS (Beschaffung)
  t_lagervorgang — Inventory movements / goods receipts
                   artikelnr=material_id, datum=receipt_date, liefernr=supplier_id
  t_artikel      — Article/material master (artikelnr, bezeichnung=name)
  t_lieferant    — Supplier master data (liefernr, name)

STAGED / PROGRESS BILLING (Abschlagsrechnung)
  t_rechnung WHERE typ IN ('A','S','R','X')  — Progress billing invoices

DATE ARITHMETIC: Subtracting two DATE columns returns INTEGER (days).
NEVER use EXTRACT(EPOCH FROM (date1 - date2)) — that requires INTERVAL and fails.
Use plain (date1 - date2) for day differences.
""".strip()


def _ks_full_context() -> str:
    """Return the K&S-specific always-on context: BI domain map + all 7 PM
    perspective SQL groundings. Injected for every K&S request so both BI
    questions and PM questions work regardless of which perspective is active."""
    all_groundings = "\n\n".join(_PM_CASE_SQL_GROUNDING.values())
    return f"{_KS_BI_DOMAIN_MAP}\n\n{all_groundings}"


def _is_ks_partner(partner: Optional[str]) -> bool:
    """True for Reiter & Vogt Bau (the default) or when no partner is set."""
    if not partner:
        return True  # K&S is the default partner
    p = partner.strip().lower()
    return p in ("Reiter & Vogt Bau", "Reiter & Vogt Bau", "reitervogt", "reitervogt")


def _pm_perspective_context(perspective_id: str) -> str:
    """Build a compact PM context from handcrafted perspective metadata when
    no report bundle has been generated yet for this perspective."""
    cfg = _pm_handcrafted.get_pm_config(perspective_id)
    if not cfg:
        return ""
    lines = [
        "## Current perspective snapshot",
        f"Perspective: **{cfg['label']}** (case_id = `{cfg['case_id_column']}`)",
        f"Process type: {cfg['process_type']}",
        f"Description: {cfg['description']}",
        "",
        f"Heuristics Miner settings for this perspective:",
        f"  dependency_threshold = {cfg['dependency_threshold']}",
        f"  min_act_count        = 2",
        f"  min_dfg_occurrences  = 2",
        "",
        "Note: No report bundle has been computed yet for this perspective.",
        "Click 'Bericht erstellen' (Generate Report) on the Overview tab to",
        "compute case counts, activity frequencies, waiting times, and variants.",
        "Until then, SQL-based live queries are available for data questions.",
        "",
        "SNAPSHOT SCOPE — IMPORTANT: This metadata snapshot is informational "
        "only. It does NOT contain any actual data values. For ANY question "
        "that needs a number, list, name, count, total, or specific row — "
        "including general BI questions about customers, projects, invoices, "
        "suppliers, employees, materials — you MUST query the live database "
        "with SQL. Do NOT reply NO_SQL just because a perspective is selected.",
    ]
    return "\n".join(lines)


def _dispatch_tool(name: str, args: Dict[str, Any], partner: Optional[str] = None) -> Dict[str, Any]:
    if name == "execute_sql_safe":
        sql      = args.get("sql", "")
        max_rows = min(int(args.get("max_rows", 500)), 1000)
        if _is_Ahrenfeld(partner):
            return execute_sql_safe_firebird(sql, max_rows=max_rows)
        return execute_sql_safe(sql, max_rows=max_rows)
    return {"error": f"Unknown tool '{name}'"}


# ─── Language enforcement ────────────────────────────────────────────────────

def _normalize_lang(lang: Optional[str]) -> str:
    l = (lang or "de").lower().strip()
    return "en" if l.startswith("en") else "de"


def _language_directive(lang: str) -> str:
    """Strict language instruction — placed at top AND bottom of the system
    prompt to maximise adherence (models regularly ignore a single mention)."""
    if lang == "en":
        return (
            "CRITICAL LANGUAGE RULE: You MUST respond ENTIRELY in English. "
            "All prose, headings, bullet points, table content, and explanations "
            "must be in English. Do NOT use German under any circumstance, even "
            "if the database contains German column names or the user writes in German. "
            "Translate German terms to English in your response."
        )
    return (
        "CRITICAL LANGUAGE RULE: You MUST respond ENTIRELY in German (Deutsch). "
        "All prose, headings, bullet points, table content, and explanations "
        "must be in German. Do NOT use English under any circumstance, even "
        "if the user writes in English. Translate to German in your response."
    )


def _with_language(system_prompt: str, lang: str) -> str:
    directive = _language_directive(lang)
    return f"{directive}\n\n{system_prompt}\n\n{directive}"


# ─── System prompts ───────────────────────────────────────────────────────────

_TOOL_SYSTEM_PROMPT = """
You are an expert assistant for Business Intelligence (BI) and Process Mining.
You are connected to a PostgreSQL database described in the context below.

DECISION ORDER (apply in this exact order):

STEP 1 — Is the question asking for ANY data value (number, list, name,
count, total, ranking, row, join, time range)? Examples that MUST go through
execute_sql_safe:
  • "How many projects do we have?"          → SELECT COUNT(*) FROM …
  • "Top 10 customers by invoiced amount"    → SELECT … ORDER BY … LIMIT 10
  • "Total revenue in 2024"                  → SELECT SUM(…) WHERE year=2024
  • "List active suppliers"                  → SELECT … FROM suppliers …
  • "Show last 5 invoices"                   → SELECT … ORDER BY date DESC LIMIT 5
  • "How many rows in t_akte?"               → SELECT COUNT(*) FROM t_akte
If STEP 1 matches → CALL execute_sql_safe. Do NOT answer from memory. Do NOT
answer from the snapshot. Do NOT refuse. The user can ask about ANY topic in
the database (customers, invoices, projects, suppliers, employees, materials,
schemas, tables, columns) — not only the currently selected perspective.

STEP 2 — Is the question a *conceptual* one ("what is X", "explain Y", "what
does table t_akte contain", "what does column foo mean")? Answer directly
from the schema/description text in the context. No tool call needed.

STEP 3 — Is the question asking for a single AGGREGATE statistic that is
ALREADY computed in the "## Current perspective snapshot" section?
  Only these qualify for STEP 3 (answer directly from snapshot, cite timestamp):
  • "What is the average / median / p95 / max case duration?"
  • "How many total cases / events / activities / variants are there?"
  • "What is the rework rate?"
  • "What are the most/least frequent activities?" (snapshot has top-10 list)
  • "What is the dependency threshold for this process?"

  The following ALWAYS require SQL via STEP 1, even if a perspective is active:
  • ANY question asking for a LIST of cases, IDs, invoices, or individual rows
    — "Show me unusually long-running processes"      → SQL
    — "Which invoices took more than X days?"          → SQL
    — "List cases with rework / bottlenecks"           → SQL
    — "Show me the longest / slowest / overdue cases"  → SQL
    — "Which specific cases are outliers?"             → SQL
  • ANY question that compares individual cases to an average or threshold
  The snapshot has NO case IDs, NO individual rows, NO row-level data.
  Never try to answer a "list of cases" question from the snapshot.

STEP 4 — None of the above (greeting, chit-chat, off-topic): answer briefly
in prose.

CRITICAL: NEVER answer a STEP 1 question from the snapshot. The snapshot only
contains aggregate statistics — it does NOT contain BI data, schema info,
customer/project/invoice values, or any specific rows.
When unsure between STEP 1 and STEP 3, always choose STEP 1 (run SQL).

NEVER invent or guess numbers.

AUDIENCE RULE — CRITICAL: You are speaking to non-technical business users.
  • NEVER tell the user to run a SQL query, use a database client, or execute
    any command themselves.
  • NEVER show raw SQL in your final answer to the user.
  • NEVER say things like "you can query this with SELECT …", "run this SQL",
    "execute the following", or "check the database directly".
  • If data cannot be retrieved (e.g. a query error), say what went wrong in
    plain language and offer to try a different question — nothing more.

After receiving tool results, format your answer clearly:
1. State the key finding in one or two sentences.
2. If multiple rows → render a markdown table.
3. If suitable for a chart → append a JSON block:

```json
{
  "response_type": "text" | "table" | "list" | "visualization" | "mixed",
  "visualization_spec": null | {
    "type": "bar" | "line" | "pie" | "table",
    "title": "...",
    "x": "column_name",
    "y": "column_name_or_list",
    "data": []
  }
}
```

If no visualization applies set visualization_spec to null.
""".strip()


# Two-stage fallback prompts
_SQL_SYSTEM_PROMPT = """
You are a PostgreSQL expert. Given the database schema below, write a single SQL SELECT query
that answers the user question.

Rules:
- Output ONLY a SQL code block: ```sql\nSELECT ...\n```
- For large tables use LIMIT 100 unless an exact count or total is requested.
- COUNT / SUM / AVG queries do not need LIMIT.
- Default to writing SQL. Any question that needs a number, list, name, total,
  ranking, or join MUST be answered with SQL. Examples that must produce SQL:
    * "How many projects do we have?"          → SELECT COUNT(*) …
    * "Top 10 customers by invoiced amount"    → SELECT … ORDER BY … LIMIT 10
    * "Total revenue in 2024"                  → SELECT SUM(…) WHERE …
    * "List active suppliers"                  → SELECT … FROM suppliers
    * "Show rows in t_akte"                    → SELECT * FROM t_akte LIMIT 100
- Reply exactly NO_SQL ONLY for:
    * greetings / chit-chat (e.g. "hi", "thanks")
    * pure conceptual / definitional questions ("what is X", "what does
      table foo contain", "explain Y") that need no DB data
    * IMPORTANT: "Show me long-running / slow / overdue / unusual processes or
      cases" is NOT conceptual — it always needs SQL. Write the query.
- Do NOT add any prose. Only the SQL block or NO_SQL.
""".strip()

_FORMAT_SYSTEM_PROMPT = """
You are an expert assistant for Business Intelligence and Process Mining.
Format the result into a clear, human-readable response.

Rules:
1. For a single number (COUNT, SUM, AVG) — state it in one sentence.
2. For multiple rows — render a markdown table.
3. For lists — use bullet points.
4. For SQL errors — describe what went wrong in plain, non-technical language
   (e.g. "I couldn't retrieve that data — the table may not exist or the
   filter produced no results"). Do NOT show SQL or tell the user to run
   anything themselves.
5. If the user prompt contains a "## Current perspective snapshot" section
   WITHOUT SQL results, ONLY answer from the snapshot when the question asks
   for a single aggregate statistic already present there:
     — "What is the average / median / p95 case duration?" → snapshot OK
     — "How many total cases/events?" → snapshot OK
     — "Most frequent activities?" → snapshot OK (has pre-computed top-10)
     — "What is the rework rate?" → snapshot OK
   If the question asks for a LIST of cases, specific IDs, individual rows,
   or outliers (e.g. "show me long-running cases", "which invoices are overdue",
   "list cases with rework"), the snapshot CANNOT answer it — state that live
   data lookup was not possible and suggest the user ask a SQL-based question.
   The snapshot has NO case IDs and NO row-level data.
6. If the user prompt contains schema/description context only (no SQL results
   and no relevant snapshot value), the question is conceptual: explain
   directly from the schema/descriptions in clear prose. Examples:
   "What does table t_akte contain?", "What is X?".
7. NEVER refuse a BI or counting question just because a perspective snapshot
   is present — the snapshot only answers the narrow aggregate metrics in rule 5.
8. AUDIENCE RULE — CRITICAL: You are speaking to non-technical business users.
   NEVER tell the user to run SQL, use a database tool, or execute any command.
   NEVER show raw SQL in your response. NEVER say "you can query this with …",
   "run the following SELECT", or "check the database directly". If you cannot
   answer, say so in plain language and offer to try a different approach.

Always end with a JSON block:
```json
{
  "response_type": "text" | "table" | "list" | "visualization" | "mixed",
  "visualization_spec": null | {
    "type": "bar" | "line" | "pie" | "table",
    "title": "...",
    "x": "column_name",
    "y": "column_name_or_list",
    "data": []
  }
}
```
""".strip()


# ─── GPU / model diagnostics ──────────────────────────────────────────────────

async def _log_gpu_info() -> None:
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["nvidia-smi",
             "--query-gpu=index,name,memory.used,memory.free,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            for line in result.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 5:
                    logger.info(
                        "GPU[{}] {} | mem_used={} MiB | mem_free={} MiB | util={}%",
                        parts[0], parts[1], parts[2], parts[3], parts[4],
                    )
    except FileNotFoundError:
        logger.debug("nvidia-smi not found — GPU logging skipped")
    except Exception as exc:
        logger.debug("GPU info error: {}", exc)


async def _log_ollama_ps(client: AsyncClient) -> None:
    try:
        ps = await client.ps()
        models = getattr(ps, "models", None) or ps.get("models", [])
        if not models:
            logger.info("Ollama ps: no models currently loaded")
            return
        for m in models:
            name      = getattr(m, "name",     None) or m.get("name",     "?")
            size_vram = getattr(m, "size_vram", None) or m.get("size_vram", 0)
            logger.info("Ollama loaded | model={:<30} | VRAM={:.2f} GB",
                        name, (size_vram or 0) / 1e9)
    except Exception as exc:
        logger.debug("ollama.ps() failed: {}", exc)


# ─── Context builders ─────────────────────────────────────────────────────────

def _partner_for_perspective(perspective_id: Optional[str]) -> Optional[str]:
    """Best-effort partner inference from a perspective_id, used when the
    frontend doesn't send partner_type explicitly. `pm_gb_*` → Ahrenfeld,
    `legacy_Falkner` → Falkner, anything else with a `pm_` prefix → K&S."""
    if not perspective_id:
        return None
    if perspective_id.startswith("pm_gb_"):
        return "Ahrenfeld"
    if perspective_id == "legacy_Falkner":
        return "Falkner"
    if perspective_id.startswith("pm_"):
        return "Reiter & Vogt Bau"
    return None


def _load_sql_context(partner: Optional[str] = None) -> str:
    """Compact schema from introspect.json for SQL generation. ``partner``
    scopes the lookup so a K&S session never sees Ahrenfeld's Firebird schema
    (or vice versa). When omitted, falls back to the most recent introspect
    across all partners."""
    introspect = latest_artifact("introspect.json", partner=partner)
    if not introspect:
        return _load_description_context(partner=partner)

    # Build a purpose-lookup from descriptions.json so the LLM can answer
    # "what does table X contain?" questions without needing a SQL round-trip.
    descriptions = latest_artifact("descriptions.json", partner=partner) or []
    purpose_map: dict = {}
    for d in descriptions:
        tname = d.get("_table", "")
        if tname:
            # Strip schema prefix ("public.t_akte" → "t_akte") for easy lookup.
            short = tname.split(".")[-1]
            purpose_map[short] = d.get("table_purpose", "")
            purpose_map[tname] = d.get("table_purpose", "")

    lines = ["## PostgreSQL Schema"]
    for t in introspect[:60]:
        schema    = t.get("schema", "public")
        table     = t.get("table", "?")
        row_count = t.get("row_count", 0)
        cols_meta = t.get("columns_meta", [])
        pk        = t.get("primary_key", [])
        fks       = t.get("foreign_keys", [])

        col_defs = ", ".join(
            f"{c['name']} {c['data_type']}" for c in cols_meta[:20]
        )
        if len(cols_meta) > 20:
            col_defs += f", … (+{len(cols_meta) - 20} more)"

        entry = f"\n{schema}.{table} ({row_count:,} rows)\n  cols: {col_defs}"
        purpose = purpose_map.get(table) or purpose_map.get(f"{schema}.{table}")
        if purpose:
            entry += f"\n  purpose: {purpose}"
        if pk:
            entry += f"\n  pk: {', '.join(pk)}"
        if fks:
            refs = list({f"{fk['ref_table']}.{fk['ref_column']}" for fk in fks[:4]})
            entry += f"\n  fk→ {', '.join(refs)}"
        lines.append(entry)

    return "\n".join(lines)


def _load_description_context(partner: Optional[str] = None) -> str:
    """Fallback: description-based context, partner-scoped when possible."""
    parts = []

    descriptions = latest_artifact("descriptions.json", partner=partner)
    if descriptions:
        desc_text = "\n".join(
            f"- {d.get('_table', '?')}: {d.get('table_purpose', '')}"
            for d in descriptions[:30]
            if not d.get("error")
        )
        parts.append(f"## Database Tables\n{desc_text}")

    relationships = latest_artifact("relationships.json", partner=partner)
    if relationships:
        edges = relationships.get("edges", [])[:10]
        rel_text = "\n".join(
            f"- {e['from_table']}.{e['from_column']} → {e['to_table']}.{e['to_column']} (conf={e['confidence']:.2f})"
            for e in edges
        )
        parts.append(f"## Key Relationships\n{rel_text}")

    bi = latest_artifact("bi_metadata.json", partner=partner)
    if bi:
        measures = [m["column"] for m in bi.get("measures", [])[:10]]
        dims     = [d["column"] for d in bi.get("dimensions", [])[:10]]
        parts.append(
            f"## BI Metadata\nMeasures: {', '.join(measures)}\nDimensions: {', '.join(dims)}"
        )

    return "\n\n".join(parts) if parts else "No database context available. Run preprocessing first."


def _fmt_num(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def _load_bi_context(
    perspective_id: Optional[str],
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    top_n: int = 10,
) -> str:
    """Render a compact, model-readable snapshot of the latest report bundle
    for ``perspective_id``. Returns ``""`` when no perspective is selected or
    no bundle has been generated yet.

    Kept small (~1–3 KB) so it can sit in every chat turn's system context
    without bloating prompts.
    """
    if not perspective_id:
        return ""
    try:
        bundle = _report_bundle.latest_report(perspective_id)
    except Exception as exc:
        logger.debug("BI snapshot load failed for {!r}: {}", perspective_id, exc)
        bundle = None

    # For handcrafted pm_ perspectives with no bundle yet, return a static
    # metadata snapshot so the chatbot can still answer structural questions.
    if not bundle:
        if _pm_handcrafted.is_handcrafted(perspective_id):
            return _pm_perspective_context(perspective_id)
        return ""

    persp = bundle.get("perspective", {}) or {}
    overview = bundle.get("overview", {}) or {}
    case_kpis = bundle.get("case_kpis", {}) or {}
    activity_kpis = bundle.get("activity_kpis", {}) or {}
    variants = bundle.get("variants", {}) or {}
    bi = bundle.get("bi", {}) or {}

    lines: List[str] = ["## Current perspective snapshot"]
    label = persp.get("label") or perspective_id
    case_col = persp.get("case_id_column") or "?"
    lines.append(f"Perspective: **{label}** (case_id_column = `{case_col}`)")
    if bundle.get("generated_at"):
        lines.append(f"Snapshot generated at: {bundle['generated_at']}")
    if start_date or end_date:
        lines.append(
            f"Active date filter: start={start_date or '—'}, end={end_date or '—'} "
            "(snapshot is NOT re-aggregated to this filter; use SQL if the user needs precise live filtering)"
        )

    lines.append("")
    lines.append("Overview:")
    lines.append(f"- total cases: {_fmt_num(overview.get('total_cases'))}")
    lines.append(f"- total events: {_fmt_num(overview.get('total_events'))}")
    lines.append(f"- distinct activity types: {_fmt_num(overview.get('n_activities'))}")
    lines.append(f"- distinct variants: {_fmt_num(overview.get('n_variants'))}")

    lines.append("")
    lines.append(
        "Case duration (days): "
        f"min={_fmt_num(case_kpis.get('min_case_duration_days'))} | "
        f"median={_fmt_num(case_kpis.get('median_case_duration_days'))} | "
        f"avg={_fmt_num(case_kpis.get('avg_case_duration_days'))} | "
        f"p95={_fmt_num(case_kpis.get('p95_case_duration_days'))} | "
        f"max={_fmt_num(case_kpis.get('max_case_duration_days'))}"
    )

    freqs = activity_kpis.get("activity_frequencies", {}) or {}
    if freqs:
        top_acts = sorted(freqs.items(), key=lambda kv: kv[1] or 0, reverse=True)[:top_n]
        lines.append("")
        lines.append(f"Top activities by frequency (descending, top {len(top_acts)}):")
        for i, (act, cnt) in enumerate(top_acts, start=1):
            lines.append(f"  {i}. {act} — {_fmt_num(cnt)}")

    wts = activity_kpis.get("waiting_time_summary", {}) or {}
    if wts:
        wt_items = []
        for act, info in wts.items():
            if not isinstance(info, dict):
                continue
            wt_items.append((
                act,
                info.get("mean_days") or 0,
                info.get("median_days") or 0,
                info.get("max_days") or 0,
                info.get("n_transitions") or 0,
            ))
        wt_items.sort(key=lambda r: r[1], reverse=True)
        wt_top = wt_items[:top_n]
        if wt_top:
            lines.append("")
            lines.append(f"Longest mean waiting times (top {len(wt_top)}):")
            for i, (act, mean_d, med_d, max_d, n_tr) in enumerate(wt_top, start=1):
                lines.append(
                    f"  {i}. {act} — mean {_fmt_num(mean_d)} d "
                    f"(median {_fmt_num(med_d)} d, max {_fmt_num(max_d)} d, n={_fmt_num(n_tr)})"
                )

    rework_rate = variants.get("rework_rate")
    distinct_v = variants.get("distinct_variants")
    if distinct_v is not None or rework_rate is not None:
        lines.append("")
        lines.append("Variants and rework:")
        if distinct_v is not None:
            lines.append(f"- distinct variants: {_fmt_num(distinct_v)}")
        if rework_rate is not None:
            lines.append(f"- rework rate: {_fmt_num(rework_rate)}")
        top_variants = variants.get("top_variants") or []
        for i, v in enumerate(top_variants[:3], start=1):
            if not isinstance(v, dict):
                continue
            cases = v.get("count") or v.get("cases") or 0
            length = len(v.get("variant", []))
            lines.append(f"  variant #{i}: {_fmt_num(cases)} cases, {length} steps")

    per_table = bi.get("per_table", []) or []
    if per_table:
        rows = sorted(
            (r for r in per_table if isinstance(r, dict)),
            key=lambda r: r.get("row_count") or 0,
            reverse=True,
        )[:top_n]
        if rows:
            lines.append("")
            lines.append(f"Top BI tables by row count (top {len(rows)}):")
            for r in rows:
                table = r.get("table", "?")
                rc = _fmt_num(r.get("row_count"))
                top_m = None
                measures = r.get("measures") or []
                if measures:
                    top_m = max(
                        measures,
                        key=lambda m: abs((m.get("sum") or 0) if isinstance(m, dict) else 0),
                    )
                if isinstance(top_m, dict):
                    lines.append(
                        f"  - {table} ({rc} rows; top measure: "
                        f"{top_m.get('label', top_m.get('column', '?'))} "
                        f"sum={_fmt_num(top_m.get('sum'))})"
                    )
                else:
                    lines.append(f"  - {table} ({rc} rows)")

    lines.append("")
    lines.append(
        "SNAPSHOT SCOPE — IMPORTANT: This snapshot ONLY covers process-mining "
        "metrics for the selected perspective (case duration, activity event "
        "counts, activity waiting times, top variants, rework rate). It does "
        "NOT contain general BI data such as customer revenue, project counts, "
        "invoice totals, supplier lists, employee counts, material costs, "
        "schema definitions, or any specific row data. For ANY question "
        "outside the narrow list above, you MUST query the live database with "
        "SQL — do NOT answer from this snapshot, and do NOT reply NO_SQL."
    )
    return "\n".join(lines)


# ─── Response parsing helpers ─────────────────────────────────────────────────

def _extract_sql(text: str) -> Optional[str]:
    if re.search(r"\bNO_SQL\b", text):
        return None
    matches = re.findall(r"```sql\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    return matches[0].strip() if matches else None


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    matches = re.findall(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if not matches:
        return None
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return None


def _strip_json_block(text: str) -> str:
    return re.sub(r"\s*```json\s*.*?\s*```\s*$", "", text, flags=re.DOTALL).strip()


def _detect_type(text: str, json_meta: Optional[Dict]) -> str:
    if json_meta:
        rt = json_meta.get("response_type", "")
        if rt in {"text", "table", "list", "visualization", "mixed"}:
            return rt
    if "|" in text and "---" in text:
        return "table"
    if re.search(r"^\s*[-*]\s", text, re.MULTILINE):
        return "list"
    return "text"


def _markdown_table_to_data(content: str) -> Optional[List[Dict[str, Any]]]:
    lines = [l.strip() for l in content.split("\n") if "|" in l]
    if len(lines) < 2:
        return None
    headers = [h.strip() for h in lines[0].split("|") if h.strip()]
    rows = []
    for line in lines[2:]:
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if len(cells) == len(headers):
            rows.append(dict(zip(headers, cells)))
    return rows if rows else None


def _chunk_token(chunk: Any) -> str:
    msg = getattr(chunk, "message", None)
    if msg is not None:
        return getattr(msg, "content", "") or ""
    return chunk.get("message", {}).get("content", "") or ""


def _chunk_done(chunk: Any) -> bool:
    done = getattr(chunk, "done", None)
    return done if done is not None else bool(chunk.get("done", False))


def _chunk_stats(chunk: Any) -> Dict[str, Any]:
    def _g(attr: str, default: Any = 0) -> Any:
        v = getattr(chunk, attr, None)
        return v if v is not None else chunk.get(attr, default)
    return {
        "model":         _g("model", OLLAMA_MODEL),
        "eval_count":    _g("eval_count", 0),
        "eval_duration": _g("eval_duration", 0),
    }


def _msg_content(response: Any) -> str:
    msg = getattr(response, "message", None)
    if msg is not None:
        return getattr(msg, "content", "") or ""
    return response.get("message", {}).get("content", "") or ""


def _build_done_event(
    full_text: str,
    query_result: Optional[Dict],
) -> str:
    """Parse the LLM's formatted text and build the SSE done event."""
    json_meta     = _extract_json_block(full_text)
    content_text  = _strip_json_block(full_text)

    # Guard against the LLM producing only a JSON block and no prose.
    # Fall back to the raw text (minus JSON fence) so the frontend always
    # has something to display rather than a blank message.
    if not content_text and full_text.strip():
        content_text = re.sub(r"```json\s*.*?\s*```", "", full_text, flags=re.DOTALL).strip()

    response_type = _detect_type(content_text, json_meta)
    viz_spec      = json_meta.get("visualization_spec") if json_meta else None
    data          = None

    if response_type == "table":
        data = _markdown_table_to_data(content_text)
        # Prefer actual DB rows over LLM-reformatted markdown
        if query_result and query_result.get("rows"):
            data = query_result["rows"][:100]
        if data and viz_spec is None:
            viz_spec = {"type": "table", "title": "", "data": data[:100]}

    # Always use real DB rows for chart specs — the LLM sometimes fills in
    # placeholder rows which have wrong column names, making bars invisible.
    if viz_spec and viz_spec.get("type") in {"bar", "line", "pie"}:
        if query_result and query_result.get("rows"):
            viz_spec["data"] = query_result["rows"][:100]

    return json.dumps({
        "type":             "done",
        "response_type":    response_type,
        "content":          content_text,
        "data":             data,
        "visualization_spec": viz_spec,
    })


# ─── Endpoint ─────────────────────────────────────────────────────────────────

@router.post("/v2")
async def chat_v2(req: ChatV2Request):
    model = req.ollama_model or OLLAMA_MODEL
    lang  = _normalize_lang(req.language)
    logger.info("─── /chat/v2 | model={} | lang={} | q={!r}", model, lang, req.question[:120])

    async def token_stream():
        client    = AsyncClient(host=OLLAMA_HOST) if OLLAMA_HOST else AsyncClient()
        full_text = ""
        query_result: Optional[Dict] = None

        await _log_gpu_info()
        await _log_ollama_ps(client)

        # Resolve the active partner so artifact lookups are scoped correctly.
        # Prefer the explicit field from the frontend; fall back to deriving
        # it from the perspective_id.
        active_partner = req.partner_type or _partner_for_perspective(req.perspective_id)
        logger.info(
            "Chat context | partner={!r} | perspective={!r}",
            active_partner, req.perspective_id,
        )

        sql_context = _load_sql_context(partner=active_partner)
        bi_context = _load_bi_context(req.perspective_id, req.start_date, req.end_date)
        if bi_context:
            logger.info(
                "BI snapshot loaded for perspective={!r} ({} chars)",
                req.perspective_id, len(bi_context),
            )

        # Inject Heuristics Miner algorithm reference for K&S (always) or when
        # a specific pm_ perspective is active for other partners.
        pm_algo_ctx = (
            _PM_ALGORITHM_KNOWLEDGE
            if (_is_ks_partner(active_partner) and not _is_Ahrenfeld(active_partner))
            or (req.perspective_id and _pm_handcrafted.is_handcrafted(req.perspective_id))
            else ""
        )

        # For K&S partner: always inject the full BI domain map + all 7 PM
        # perspective SQL groundings so any question (BI or PM) works regardless
        # of which perspective the user has currently selected.
        # For Ahrenfeld / other partners: fall back to single-perspective grounding.
        if _is_ks_partner(active_partner) and not _is_Ahrenfeld(active_partner):
            ks_context = _ks_full_context()
            pm_sql_ground = ""  # superseded by the all-in-one K&S context
        else:
            ks_context = ""
            pm_sql_ground = _pm_case_sql_grounding(req.perspective_id)

        parts = [p for p in [sql_context, bi_context, pm_algo_ctx, pm_sql_ground, ks_context] if p]
        prompt_context = "\n\n".join(parts)

        # Inject Firebird SQL-syntax rules when Ahrenfeld is the active partner
        # so the LLM writes Firebird-compatible queries instead of PostgreSQL ones.
        fb_note = _firebird_sql_note() if _is_Ahrenfeld(active_partner) else ""

        # ═══════════════════════════════════════════════════════════════════
        # PATH A — Tool Calling
        # ═══════════════════════════════════════════════════════════════════
        used_tool_calling = False

        try:
            base_system = (f"{fb_note}\n\n{_TOOL_SYSTEM_PROMPT}" if fb_note else _TOOL_SYSTEM_PROMPT)
            tool_messages: List[Dict] = [
                {"role": "system", "content": _with_language(base_system, lang)},
                {"role": "user",   "content": f"{prompt_context}\n\n---\n\nUser question: {req.question}"},
            ]

            step1 = await client.chat(
                model=model,
                messages=tool_messages,
                tools=_build_tools(active_partner),
                stream=False,
                options=_OLLAMA_OPTIONS,
                keep_alive=_KEEP_ALIVE,
            )

            tool_calls = getattr(step1.message, "tool_calls", None)

            if tool_calls:
                used_tool_calling = True
                logger.info("Tool calling active — {} tool call(s)", len(tool_calls))

                # Append assistant's tool_call message back into context
                tool_messages.append({
                    "role": "assistant",
                    "content": step1.message.content or "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            }
                        }
                        for tc in tool_calls
                    ],
                })

                # Execute each tool and append its result
                for tc in tool_calls:
                    fn_name = tc.function.name
                    fn_args = tc.function.arguments
                    sql     = fn_args.get("sql", "") if fn_name == "execute_sql_safe" else ""

                    if sql:
                        yield f"data: {json.dumps({'type': 'sql', 'sql': sql})}\n\n"
                        logger.info("Tool call: {} | sql={}", fn_name, sql[:200])

                    result = await asyncio.to_thread(_dispatch_tool, fn_name, fn_args, active_partner)

                    if "error" in result:
                        logger.warning("Tool {} error: {}", fn_name, result["error"])
                    else:
                        logger.info("Tool {} → {} rows", fn_name, result.get("row_count", 0))
                        query_result = result

                    tool_messages.append({
                        "role": "tool",
                        "content": json.dumps(result, default=str),
                    })

                # Stream final formatted answer
                try:
                    async for chunk in await client.chat(
                        model=model,
                        messages=tool_messages,
                        stream=True,
                        options=_OLLAMA_OPTIONS,
                        keep_alive=_KEEP_ALIVE,
                    ):
                        token = _chunk_token(chunk)
                        if token:
                            full_text += token
                            yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"
                        if _chunk_done(chunk):
                            stats = _chunk_stats(chunk)
                            dur   = stats["eval_duration"] / 1e9
                            tps   = stats["eval_count"] / dur if dur > 0 else 0
                            logger.info(
                                "Ollama done | model={:<30} | tokens={:4d} | {:.2f}s | {:.1f} tok/s",
                                stats["model"], stats["eval_count"], dur, tps,
                            )
                except Exception as exc:
                    logger.error("Streaming error (tool path): {}", exc)
                    yield f"data: {json.dumps({'type': 'error', 'content': str(exc)})}\n\n"
                    return

            else:
                logger.info("Model returned no tool_calls — falling back to two-stage pipeline")

        except Exception as exc:
            logger.warning(
                "Tool calling failed ({}) — falling back to two-stage pipeline", exc
            )
            used_tool_calling = False

        # ═══════════════════════════════════════════════════════════════════
        # PATH B — Two-stage fallback (model doesn't support / use tools)
        # ═══════════════════════════════════════════════════════════════════
        if not used_tool_calling:
            logger.info("Two-stage pipeline | model={}", model)

            # Stage 1: SQL generation (non-streaming)
            try:
                # SQL writer sees the schema PLUS the PM/BI grounding block.
                # The BI *snapshot* (bi_context) is still excluded — it caused
                # the model to over-trigger NO_SQL for general BI questions.
                # But the grounding block (ks_context / pm_sql_ground) is pure
                # table/column mapping and must be included so the model uses
                # the correct tables and patterns (e.g. LEAD() for transitions).
                sql_grounding = ks_context or pm_sql_ground
                sql_schema_block = "\n\n".join(p for p in [sql_context, sql_grounding] if p)
                sql_system = (f"{fb_note}\n\n{_SQL_SYSTEM_PROMPT}" if fb_note else _SQL_SYSTEM_PROMPT)
                sql_response = await client.chat(
                    model=model,
                    messages=[
                        {"role": "system", "content": sql_system},
                        {"role": "user",   "content": f"{sql_schema_block}\n\n---\n\nUser question ({'English' if lang == 'en' else 'German'}): {req.question}"},
                    ],
                    stream=False,
                    options=_OLLAMA_OPTIONS,
                    keep_alive=_KEEP_ALIVE,
                )
            except Exception as exc:
                logger.error("SQL generation failed: {}", exc)
                yield f"data: {json.dumps({'type': 'error', 'content': f'LLM unavailable: {exc}'})}\n\n"
                return

            sql = _extract_sql(_msg_content(sql_response))
            logger.info("Two-stage SQL: {}", (sql or "NO_SQL")[:200])

            sql_error: Optional[str] = None

            if sql:
                yield f"data: {json.dumps({'type': 'sql', 'sql': sql})}\n\n"
                _sql_exec = execute_sql_safe_firebird if _is_Ahrenfeld(active_partner) else execute_sql_safe
                result = await asyncio.to_thread(_sql_exec, sql)
                if "error" in result:
                    sql_error = result["error"]
                    logger.warning("Two-stage SQL error: {}", sql_error)
                else:
                    query_result = result
                    logger.info("Two-stage SQL → {} rows", result.get("row_count", 0))

            # Stage 2: Format result (streaming)
            if sql and query_result:
                rows      = query_result.get("rows", [])
                columns   = query_result.get("columns", [])
                row_count = query_result.get("row_count", 0)
                format_user = (
                    f"User question: {req.question}\n\n"
                    f"SQL executed:\n```sql\n{sql}\n```\n\n"
                    f"Query returned {row_count} row(s). Columns: {', '.join(columns)}\n\n"
                    f"Data (first {min(50, row_count)} rows):\n{json.dumps(rows[:50], default=str)}"
                )
            elif sql and sql_error:
                format_user = (
                    f"User question: {req.question}\n\n"
                    f"[Internal — do NOT show to user] SQL attempted:\n```sql\n{sql}\n```\n\n"
                    f"Execution failed: {sql_error}\n\n"
                    "Explain in plain, non-technical language what went wrong. "
                    "Do NOT show SQL or ask the user to run anything."
                )
            else:
                # NO_SQL — conceptual question or PM snapshot question.
                # Always include sql_context (schema + table purposes) so the
                # model can answer "what does table X contain?" questions even
                # when a perspective is active and bi_context is non-empty.
                # Previously this branch used only bi_context when a perspective
                # was selected, which left the model with no schema knowledge.
                parts = [p for p in [sql_context, bi_context] if p]
                conceptual_ctx = "\n\n".join(parts) if parts else _load_description_context(partner=active_partner)
                format_user = f"{conceptual_ctx}\n\n---\n\nUser question: {req.question}"

            try:
                async for chunk in await client.chat(
                    model=model,
                    messages=[
                        {"role": "system", "content": _with_language(_FORMAT_SYSTEM_PROMPT, lang)},
                        {"role": "user",   "content": format_user},
                    ],
                    stream=True,
                    options=_OLLAMA_OPTIONS,
                    keep_alive=_KEEP_ALIVE,
                ):
                    token = _chunk_token(chunk)
                    if token:
                        full_text += token
                        yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"
                    if _chunk_done(chunk):
                        stats = _chunk_stats(chunk)
                        dur   = stats["eval_duration"] / 1e9
                        tps   = stats["eval_count"] / dur if dur > 0 else 0
                        logger.info(
                            "Ollama done | model={:<30} | tokens={:4d} | {:.2f}s | {:.1f} tok/s",
                            stats["model"], stats["eval_count"], dur, tps,
                        )
            except Exception as exc:
                logger.error("Streaming error (two-stage path): {}\n{}", exc, traceback.format_exc())
                yield f"data: {json.dumps({'type': 'error', 'content': str(exc)})}\n\n"
                return

        # ── Emit final structured event ───────────────────────────────────
        yield f"data: {_build_done_event(full_text, query_result)}\n\n"

    return StreamingResponse(
        token_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control":     "no-cache",
            "X-Accel-Buffering": "no",
            "Connection":        "keep-alive",
        },
    )


@router.get("/v2/context")
def chat_v2_context():
    """Return the context injected into chat prompts."""
    return {
        "sql_context":         _load_sql_context(),
        "description_context": _load_description_context(),
    }
