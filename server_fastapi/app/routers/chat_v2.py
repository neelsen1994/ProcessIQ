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
from app.db.query import execute_sql_safe, execute_sql_safe_firebird, execute_sql_safe_mysql, execute_sql_safe_client_c_csv
from app.analytics import report_bundle as _report_bundle
from app.pm import pm_handcrafted as _pm_handcrafted
from app.llm_providers import LLM_PROVIDER, default_cloud_model, get_chat_client

router = APIRouter(prefix="/chat", tags=["chat"])

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")
OLLAMA_HOST  = os.getenv("OLLAMA_HOST", "")
# When LLM_PROVIDER names a cloud provider (groq, cerebras, ...), requests
# default to that provider's model instead of OLLAMA_MODEL (the Ollama-hosted
# default doesn't exist on a cloud catalog). A per-request req.ollama_model
# override still wins either way.
_DEFAULT_CHAT_MODEL = default_cloud_model() if LLM_PROVIDER != "ollama" else OLLAMA_MODEL

# Performance tuning passed with every Ollama request.
# - num_ctx 16384: full PG schema (60 tables × 20 cols) + BI snapshot + PM
#   reference + system prompt can hit ~9k tokens; 8192 caused mid-prompt
#   truncation which made the model hallucinate non-existent tables. 16384
#   gives comfortable headroom on the H100 (model+kv stays well under VRAM).
#   Overridable via OLLAMA_NUM_CTX for memory-constrained CPU deployments
#   (e.g. the Client C laptop demo, whose prompt context is much smaller)
#   where a 16384 KV cache is enough to get llama-server OOM-killed.
# - num_predict 1024: caps runaway responses; chat answers are usually shorter.
# - temperature 0: deterministic, matches the TEMPERATURE=0 env hint in compose.
# - keep_alive 30m: keeps the model resident in VRAM between requests so the
#   first call after idle doesn't pay the reload cost.
_OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "16384"))
_OLLAMA_OPTIONS: Dict[str, Any] = {
    "num_ctx":     _OLLAMA_NUM_CTX,
    "num_predict": 1024,
    "temperature": 0,
}
# Format/answer stage needs more room: a 20-row × 7-col table plus a JSON
# metadata block can easily exceed 1024 tokens. 2048 covers the worst case
# without meaningfully impacting latency (the model stops on its own earlier).
_FORMAT_OLLAMA_OPTIONS: Dict[str, Any] = {
    "num_ctx":     _OLLAMA_NUM_CTX,
    "num_predict": 2048,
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
    # cross-partner schema bleed (e.g. Client A session getting Client B's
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
    """Return the tool list, adapting the description for the active partner's DB."""
    is_fb = _is_client_b(partner)
    is_client_c = _is_client_c(partner)
    if is_fb:
        db_label = "Firebird"
        sql_label = "Firebird SELECT statement (use SELECT FIRST N instead of LIMIT N)"
    elif is_client_c:
        db_label = "SQLite (Client C RECHNUNG table)"
        sql_label = "A valid SQLite SELECT statement against the 'rechnung' table. Use LIMIT N, strftime() for dates."
    else:
        db_label = "PostgreSQL"
        sql_label = "A valid PostgreSQL SELECT statement."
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


def _is_client_b(partner: Optional[str]) -> bool:
    return bool(partner) and partner.lower().strip() in ("client_b",)


def _is_client_c(partner: Optional[str]) -> bool:
    return bool(partner) and partner.lower().strip() in ("client_c",)


def _firebird_sql_note() -> str:
    """Extra SQL syntax rules injected into system prompts when Client B (Firebird) is active."""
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


# ─── Client C RECHNUNG (SQLite) schema context ────────────────────────────────

_CLIENT_C_SQL_CONTEXT = """
## Client C — Zwei Datenquellen (Two separate backends)

ROUTING RULE (strictly followed automatically):
  - Queries referencing the `rechnung` table → SQLite backend (RECHNUNG CSV)
  - Queries referencing MySQL tables          → MySQL procmine backend
  NEVER join rechnung with MySQL tables in the same query — they are in different databases.

─────────────────────────────────────────────────────────────────────
### Backend 1 — SQLite (table: rechnung, ~453 rows)
Use standard SQLite syntax: LIMIT N, strftime() for dates, no :: casts.
FOR: customer (KUNDENNR) questions, invoice analysis, revenue per customer, payment delays.
─────────────────────────────────────────────────────────────────────

  rechnung columns:
  RNUMMER         TEXT    — Invoice number (Rechnungsnummer)
  project_id      INTEGER — Project ID (multiple invoices per project are normal)
  KUNDENNR        INTEGER — Customer number — USE THIS for all customer lookups
  invoice_date    TEXT    — Invoice date (YYYY-MM-DD)
  project_date    TEXT    — Project date (YYYY-MM-DD)
  BUCHUNGSDA      TEXT    — Booking/accounting date (YYYY-MM-DD)
  BETRAG          REAL    — Gross invoice amount (EUR — NOT cents)
  paid_amount     REAL    — Amount paid (EUR)
  netto           REAL    — Net amount excl. VAT (EUR)
  typ             TEXT    — 'Rechnung', 'A-Kontorechnung', 'Schlussrechnung', 'Gutschrift', etc.
  projektbez1     TEXT    — Project description text
  difference_FAELLIG_LASTPAYDATE REAL — Days: positive = paid early, negative = paid late
  status          TEXT    — 'PAID' or 'OPEN'
  year, month, quarter INTEGER — Derived from invoice_date

IMPORTANT — "Wie viele Projekte hat Kunde X?" means invoice count per customer (COUNT(*)),
because the BI chart counts invoice rows as "Projekte". Each invoice is counted separately
even if multiple invoices share the same project_id.

-- Wie viele Projekte hat Kunde 7364?  → Answer: 11 (invoice count)
SELECT COUNT(*) AS anzahl_projekte
FROM rechnung
WHERE KUNDENNR = 7364;

-- Projekte/Rechnungen pro Kunde (sorted by count desc)
SELECT KUNDENNR, COUNT(*) AS anzahl_projekte, ROUND(SUM(BETRAG), 2) AS umsatz_eur
FROM rechnung
WHERE KUNDENNR IS NOT NULL
GROUP BY KUNDENNR
ORDER BY anzahl_projekte DESC;

-- Revenue per customer
SELECT KUNDENNR, ROUND(SUM(BETRAG), 2) AS umsatz_eur, COUNT(*) AS rechnungen
FROM rechnung
GROUP BY KUNDENNR
ORDER BY umsatz_eur DESC;

-- Payment status summary
SELECT status, COUNT(*) AS anzahl, ROUND(SUM(BETRAG), 2) AS betrag_eur
FROM rechnung GROUP BY status;

-- Total invoiced vs paid vs outstanding
SELECT ROUND(SUM(BETRAG), 2) AS total_brutto_eur,
       ROUND(SUM(paid_amount), 2) AS total_bezahlt_eur,
       ROUND(SUM(BETRAG) - SUM(paid_amount), 2) AS total_offen_eur
FROM rechnung;

-- Late payments (paid after due date)
SELECT RNUMMER, KUNDENNR, BETRAG, difference_FAELLIG_LASTPAYDATE AS tage_zu_spaet
FROM rechnung WHERE difference_FAELLIG_LASTPAYDATE < 0
ORDER BY difference_FAELLIG_LASTPAYDATE ASC LIMIT 20;

─────────────────────────────────────────────────────────────────────
### Backend 2 — MySQL procmine
Use MySQL syntax: LIMIT N, DATE_FORMAT(), STR_TO_DATE(), CONCAT(), no :: casts.
FOR: project details, employee/Mitarbeiter labor bookings, offers/Angebote, invoice lifecycle.
─────────────────────────────────────────────────────────────────────

modul_project_important (761 rows)
  pk: project_id (int)
  key cols: project_name1 varchar, project_date varchar (YYYY-MM-DD),
            pstatus1/pstatus2/pstatus3 varchar ('f'=false/'t'=true),
            erfasst varchar (created), geaendert varchar (last modified),
            sollstd int (planned hours ×100), kosten int (planned cost)

modul_offer_important (689 rows)
  pk: offer_id (int)
  fk: project_id → modul_project_important.project_id
  key cols: offer_date varchar (YYYY-MM-DD), typ varchar ('Angebot'),
            amount int (CENTS), amount_brutto int (CENTS)

modul_invoice_important (502 rows)
  pk: invoice_id (int)
  fk: project_id → modul_project_important.project_id
  key cols: invoice_date varchar (YYYY-MM-DD),
            amount int (CENTS), paid_amount int (CENTS),
            typ varchar, payment_terms varchar, paid_at varchar

modul_invoice_paid_important (463 rows)
  pk: invoice_id (int), fk: invoice_id → modul_invoice_important
  key cols: paid_date varchar (YYYY-MM-DD), paid_amount int (CENTS), bank varchar

modul_kostenkontrolle_buchungen_important (15267 rows)  ← FOR MITARBEITER QUESTIONS
  pk: buchungsid (int)
  fk: projectid → modul_project_important.project_id
  key cols: datum varchar (YYYY-MM-DD), mitarbeiter varchar (employee name),
            soll int (planned cost CENTS), ist int (actual cost CENTS),
            sollstd int (planned hours ×100), iststd int (actual hours ×100),
            lohnstundensatz int (hourly rate CENTS)

IMPORTANT — MySQL amounts are stored in CENTS: divide by 100 for EUR.
IMPORTANT — MySQL hours (iststd, sollstd) are stored ×100: divide by 100 for real hours.

-- Top employees by actual hours
SELECT mitarbeiter,
       ROUND(SUM(iststd)/100.0, 1) AS ist_stunden,
       ROUND(SUM(ist)/100.0, 2) AS ist_kosten_eur
FROM modul_kostenkontrolle_buchungen_important
GROUP BY mitarbeiter ORDER BY ist_stunden DESC LIMIT 10;

-- Projects with most labor hours
SELECT p.project_id, p.project_name1,
       ROUND(SUM(b.iststd)/100.0, 1) AS stunden
FROM modul_project_important p
JOIN modul_kostenkontrolle_buchungen_important b ON b.projectid = p.project_id
GROUP BY p.project_id, p.project_name1
ORDER BY stunden DESC LIMIT 10;

-- Total invoiced vs paid (MySQL invoices, EUR)
SELECT ROUND(SUM(amount)/100.0, 2) AS total_eur,
       ROUND(SUM(paid_amount)/100.0, 2) AS bezahlt_eur
FROM modul_invoice_important;
""".strip()


def _client_c_full_context() -> str:
    """Domain knowledge block for Client C — injected as partner_context in the chat prompt."""
    return """
## Client C — Business Context

Client C is a German craftsmen company (Schreiner/Tischler = joinery/carpentry).

### Two data sources — use the right one per question type:

**1. rechnung (SQLite)** — for CUSTOMER questions (KUNDENNR, invoice analysis, revenue)
  - 453 invoice rows | 229 customers (KUNDENNR) | 296 internal project_ids
  - Total gross: ~5.15M EUR (amounts in EUR — NOT cents)
  - "Wie viele Projekte hat Kunde X?" → COUNT(*) per KUNDENNR (chart counts invoice rows)
    Example: KUNDENNR 7364 has 11 Rechnungen (all project_id 40502)

**2. MySQL procmine** — for EMPLOYEE/PROJECT/OFFER questions
  - modul_kostenkontrolle_buchungen_important (15267 rows) — Mitarbeiter labor bookings
  - modul_project_important (761 rows) — project master data
  - modul_offer_important (689 rows) — quotes/Angebote
  - modul_invoice_important (502 rows) — invoice lifecycle
  - Amounts in CENTS (divide by 100 for EUR); hours ×100 (divide by 100)

### Key German vocabulary
- KUNDENNR = Customer number (in rechnung SQLite table)
- Mitarbeiter = Employee (in modul_kostenkontrolle_buchungen_important)
- Buchung = Labor booking/entry
- iststd = Actual hours (×100 in MySQL)
- Angebot = Quote/offer
- Abschlagsrechnung / A-Kontorechnung = Partial invoice
- Schlussrechnung = Final/closing invoice
- difference_FAELLIG_LASTPAYDATE = days from due date to payment (negative = late)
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
  - The 7 Client A process perspectives use:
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

### The 7 Client A process perspectives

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
Each row in t_lohnvorgang is one Einsatz (deployment/work session) — one employee on one project on one day.

t_lohnvorgang columns:
  mitarbeiter  — employee ID (INTEGER: values 1,2,3,4,5,7,14 — 7 employees total)
  kundennr     — customer ID (exclude 'Urlaub','Krank','Kurzarbeit','Elternzeit','Feiertag' for actual work)
  objektnr     — project/object ID
  datum        — work date (DATE; includes future scheduled dates up to ~2046; use CURRENT_DATE filter)
  echtzeit     — ACTUAL hours worked on that Einsatz (NUMERIC, always filled, avg ~5.7h, max 65h)
  lohnstunden  — wage hours (NUMERIC, identical to echtzeit in this dataset)
  baustart     — DATE of work start (NOT a timestamp — always equals datum, CANNOT be used for duration)
  bauende      — DATE of work end   (NOT a timestamp — always equals datum, CANNOT be used for duration)
  fahrzeit     — travel time in minutes (INTEGER, nullable)
  kilometer    — distance driven in km (INTEGER, nullable)

CRITICAL — baustart and bauende are DATE columns, not timestamps.
  bauende - baustart is ALWAYS 0 for every row (both always equal datum).
  To get work duration, use echtzeit (hours) or lohnstunden — NOT bauende - baustart.

CORRECT queries:
  Total distinct employees (all time):
    SELECT COUNT(DISTINCT mitarbeiter) FROM t_lohnvorgang
    → Returns 7 (IDs: 1, 2, 3, 4, 5, 7, 14)

  Employees active recently (last 90 days):
    SELECT COUNT(DISTINCT mitarbeiter) FROM t_lohnvorgang
    WHERE datum BETWEEN CURRENT_DATE - 90 AND CURRENT_DATE

  Hours per employee:
    SELECT mitarbeiter, SUM(echtzeit) AS total_hours, COUNT(*) AS einsaetze
    FROM t_lohnvorgang
    WHERE kundennr NOT IN ('Urlaub','Krank','Kurzarbeit','Elternzeit','Feiertag')
    GROUP BY mitarbeiter ORDER BY total_hours DESC

  Hours per project:
    SELECT objektnr, SUM(echtzeit) AS total_hours, COUNT(DISTINCT mitarbeiter) AS n_employees
    FROM t_lohnvorgang
    WHERE kundennr NOT IN ('Urlaub','Krank','Kurzarbeit','Elternzeit','Feiertag')
    GROUP BY objektnr ORDER BY total_hours DESC LIMIT 20

  Einsätze / Arbeitstage with more than 10 hours worked:
    -- Per calendar day per employee (correct for "mehr als 10h pro Tag"):
    SELECT mitarbeiter, datum, SUM(echtzeit) AS stunden_gesamt, COUNT(*) AS eintraege
    FROM t_lohnvorgang
    WHERE kundennr NOT IN ('Urlaub','Krank','Kurzarbeit','Elternzeit','Feiertag')
    GROUP BY mitarbeiter, datum
    HAVING SUM(echtzeit) > 10
    ORDER BY stunden_gesamt DESC
    -- Returns 148 rows. Note: entries with echtzeit > 24 have baustart=NULL and are
    -- likely multi-day accumulated totals entered under one date, not genuine single shifts.

WRONG queries — do NOT use:
  SELECT ... FROM t_mitarbeiter                     ← table does not exist
  WHERE bauende IS NULL                             ← always returns 0 (all sessions have bauende set)
  bauende - baustart                                ← always 0, use echtzeit instead
  EXTRACT(EPOCH FROM bauende - baustart)            ← baustart/bauende are dates, not timestamps

Event log — activities per employee (case_id = mitarbeiter):
  'Arbeit begonnen'    →  t_lohnvorgang.baustart   (date only, not clock time)
  'Arbeit abgeschlossen' →  t_lohnvorgang.bauende  (date only, not clock time)
  'Stunden erfasst'    →  t_lohnvorgang.datum       (daily anchor event)

DATE ARITHMETIC: date - date → INTEGER days. NEVER use EXTRACT(EPOCH FROM ...).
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

    "pm_client_c_finance": """
## SQL Grounding — Invoice & Payment Lifecycle (pm_client_c_finance)

Uses rechnung SQLite table for customer/invoice data.
Uses MySQL modul_invoice_important for lifecycle detail.
NEVER join the two in one query.

### rechnung (SQLite) — amounts in EUR, use LIMIT N
Case ID: RNUMMER

-- Invoice type breakdown with payment status
SELECT typ, status, COUNT(*) AS anzahl, ROUND(SUM(BETRAG), 2) AS betrag_eur
FROM rechnung GROUP BY typ, status ORDER BY typ, status;

-- Open invoices
SELECT RNUMMER, KUNDENNR, BETRAG, invoice_date
FROM rechnung WHERE status = 'OPEN' ORDER BY invoice_date DESC LIMIT 20;

-- Late payments (paid after due date)
SELECT RNUMMER, KUNDENNR, BETRAG, difference_FAELLIG_LASTPAYDATE AS tage_zu_spaet
FROM rechnung WHERE difference_FAELLIG_LASTPAYDATE < 0
ORDER BY difference_FAELLIG_LASTPAYDATE ASC LIMIT 20;

-- Total invoiced vs paid vs outstanding
SELECT ROUND(SUM(BETRAG), 2) AS total_brutto_eur,
       ROUND(SUM(paid_amount), 2) AS total_bezahlt_eur,
       ROUND(SUM(BETRAG) - SUM(paid_amount), 2) AS total_offen_eur
FROM rechnung;

### modul_invoice_important (MySQL) — amounts in CENTS, divide by 100
-- Average days invoice → payment by type
SELECT typ, COUNT(*) AS n,
       ROUND(AVG(DATEDIFF(p.paid_date, i.invoice_date)), 1) AS avg_tage
FROM modul_invoice_important i
JOIN modul_invoice_paid_important p ON p.invoice_id = i.invoice_id
WHERE i.invoice_date IS NOT NULL AND p.paid_date IS NOT NULL
GROUP BY i.typ ORDER BY avg_tage DESC;
""".strip(),

    "pm_client_c_project_lifecycle": """
## SQL Grounding — Project Lifecycle (pm_client_c_project_lifecycle)

Uses rechnung (SQLite) for customer/revenue. Uses MySQL for project/labor detail.
NEVER join the two in one query.

### rechnung (SQLite) — "Wie viele Projekte hat Kunde X?" means COUNT(*) per KUNDENNR
-- KUNDENNR 7364 has 11 Rechnungen (all one project_id = 40502 but 11 invoice rows)
SELECT COUNT(*) AS anzahl_projekte FROM rechnung WHERE KUNDENNR = 7364;

-- Invoices/projects per customer
SELECT KUNDENNR, COUNT(*) AS anzahl_projekte, ROUND(SUM(BETRAG), 2) AS umsatz_eur
FROM rechnung WHERE KUNDENNR IS NOT NULL
GROUP BY KUNDENNR ORDER BY anzahl_projekte DESC;

### MySQL — project + labor detail (amounts in CENTS ÷100, hours ×100 ÷100)
-- Projects with most labor hours
SELECT p.project_id, p.project_name1,
       ROUND(SUM(b.iststd)/100.0, 1) AS ist_stunden
FROM modul_project_important p
JOIN modul_kostenkontrolle_buchungen_important b ON b.projectid = p.project_id
GROUP BY p.project_id, p.project_name1 ORDER BY ist_stunden DESC LIMIT 10;

-- Top employees by hours worked
SELECT mitarbeiter, ROUND(SUM(iststd)/100.0, 1) AS stunden
FROM modul_kostenkontrolle_buchungen_important
GROUP BY mitarbeiter ORDER BY stunden DESC LIMIT 10;
""".strip(),
}


def _pm_case_sql_grounding(perspective_id: Optional[str]) -> str:
    if not perspective_id:
        return ""
    return _PM_CASE_SQL_GROUNDING.get(perspective_id, "")


# ─── Client A always-on context ────────────────────────────────────────────────────
# Injected for every Client A chat regardless of which perspective (if any) is selected.
# Gives the LLM the full table→domain mapping so BI + PM questions work without
# requiring the user to pick the matching perspective first.

_KS_BI_DOMAIN_MAP = """
## Client A Database — BI Domain & Table Reference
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
    """Return the Client A-specific always-on context: BI domain map + all 7 PM
    perspective SQL groundings. Injected for every Client A request so both BI
    questions and PM questions work regardless of which perspective is active."""
    all_groundings = "\n\n".join(_PM_CASE_SQL_GROUNDING.values())
    return f"{_KS_BI_DOMAIN_MAP}\n\n{all_groundings}"


def _is_ks_partner(partner: Optional[str]) -> bool:
    """True for Client A (the default) or when no partner is set."""
    if not partner:
        return True  # Client A is the default partner
    p = partner.strip().lower()
    return p in ("client_a", "client_a", "client_a", "client_a")


# ─── Client B always-on context ─────────────────────────────────────────────
# Injected for every Client B (Firebird) chat so both BI and PM questions work
# without requiring the user to select a specific perspective first.
# All SQL examples use Firebird syntax (SELECT FIRST N, DATEDIFF, no CTEs).

_GB_BI_DOMAIN_MAP = """
## Client B Database — BI Domain & Table Reference (Firebird)
For ANY question that needs actual data, call execute_sql_safe.
This database is Firebird — use SELECT FIRST N (not LIMIT), DATEDIFF for date differences,
no CTEs (WITH...AS not supported), CAST() not ::.

ORDERS & OPERATIONS
  !! DISAMBIGUATION !!
  ORDERS    = Kundenaufträge (CUSTOMER orders) — use for order lifecycle, Auftrag, Auftragsabwicklung
  ORDERINGS = Bestellungen / Einkäufe (PROCUREMENT purchase orders) — use only for supplier/purchasing questions
  Never query ORDERINGS for customer order questions. Never query ORDERS for procurement questions.

  ORDERS            — Core order table (~18,631 rows)
                      ORD_ID=order_id, ORD_CREATIONDATE=created, ORD_ARCHIVINGDATE=archived,
                      ORD_AD_DATE=confirmed_date, ORD_INVOICEDATE=invoice_date
  ORDERSCHANGELOG   — Order state/type transitions
                      OCL_ORD_ID=order_id, OCL_TIMESTAMP=when, OCL_ORS_ID_OLD/NEW=status_ids
  ORDERSTATUS       — Status name lookup (ORS_ID, ORS_NAME)
  ORDERTYPES        — Type name lookup (ORT_ID, ORT_DISPLAYNAME)

FINANCE — ACCOUNTS RECEIVABLE (AR)
  CUSTOMERINVOICE   — Customer invoices (~12,115 rows)
                      CIN_ID=invoice_id, CIN_INVOICEDATE=issued, CIN_CREATED=drafted,
                      CIN_AD_DATE=due_date, CIN_AD_DATE2=final_due, CIN_CLOSEDATE=closed_date,
                      CIN_DATEOFPAYMENT=payment_date (WARNING: always filled — unreliable)
                      CIN_CUS_ID=customer_id (FK→CUSTOMER.CUS_ID),
                      CIN_ADA_ID=address_id (FK→ADDRESSDATA.ADA_ID — use for customer name)
                      CUSTOMER NAME join: JOIN ADDRESSDATA ada ON ada.ADA_ID = cin.CIN_ADA_ID → ada.ADA_NAME1
                      CORRECT open invoice filter: WHERE CIN_CLOSEDATE IS NULL  (~224 open)
                      OVERDUE filter: WHERE CIN_CLOSEDATE IS NULL AND CIN_AD_DATE < CURRENT_DATE
  CUSTOMERPAYMENTS  — Payment transactions (~11,947 rows)
                      CPA_CIN_ID=invoice_id, CPA_DATE=payment_date, CPA_AMOUNT=amount
  CUST_INV_REMINDS  — Dunning / payment reminders
                      CRI_CIN_ID=invoice_id, CRI_DATE=reminder_date, CRI_REM_ID=reminder_type
  REMINDERDEF       — Reminder type lookup (REM_ID, REM_SEQUENCE, REM_NAME)

FINANCE — ACCOUNTS PAYABLE (AP)
  SUPPLIERINVOICE   — Supplier invoices (~17,268 rows)
                      SIN_ID=invoice_id, SIN_INBOXDATE=received, SIN_INVOICEDATE=booked,
                      SIN_AD_DATE=due_date, SIN_AD_DATE2=final_due,
                      SIN_CASHDISCOUNTDATE1/2/3=skonto_windows, SIN_VALUTADATE=value_date
  SUPPLIERPAYMENTS  — Supplier payment transactions (~17,333 rows)
                      SPA_SIN_ID=invoice_id, SPA_DATE=payment_date

PROCUREMENT
  ORDERINGS         — Purchase orders (~23,341 rows)
                      ONS_ID=po_id, ONS_NR=po_number, ONS_CREATIONDATE=created,
                      ONS_QUOTATIONDATE=quotation, ONS_DELIVERYDATEREQ=requested_delivery,
                      ONS_DELIVERYDATEGIV=promised_delivery, ONS_DELIVERYDATE=actual_delivery
  STOCKTRACKING     — Goods receipts (STR_ONS_ID=po_id, STR_DATE=receipt_date)
  DELIVERYNOTES     — Delivery notes (DNO_ID, DNO_DATE=issued, DNO_RECEIPTDATE=confirmed)
  DELIVERYNOTEITEMS — Line items (DNI_ORD_ID=order_id, DNI_DNO_ID=delivery_note_id)

WORKFORCE & TIME TRACKING
  TIMERECORDS       — Individual time bookings (~118,215 rows)
                      TIR_ID=record_id, TIR_TEM_ID=timeemployee_id,
                      TIR_FROM_TIME=start_time, TIR_TO_TIME=end_time, TIR_AVT_ID=activity_id,
                      TIR_COC_ID=cost_center_id,
                      TIR_VALUE=hours_worked (use this for SUM of hours — pre-computed),
                      TIR_LABOURCOSTS=labour_cost_eur (use this for SUM of cost)
                      NOTE: Do NOT join TIMEEMPLOYEE to EMPLOYEES — TEM_EMP_ID ≠ EMP_ID.
                            Use TEM_EMP_ID as numeric employee identifier directly.
  TIMEEMPLOYEE      — Employee-day link (TEM_ID, TEM_EMP_ID=employee_id, TEM_DATE=work_date)
  ACTIVITIES        — Activity name lookup (AVT_ID, AVT_NAME)
  EMPLOYEES         — Employee master data (EMP_ID, EMP_FIRSTNAME, EMP_LASTNAME, EMP_NR)
  STAFFPLANNING     — Weekly capacity plans (SPL_ID, SPL_DATE, SPL_YEAR, SPL_KW=calendar_week,
                      SPL_CONTINGENTSUM=planned_capacity, SPL_SCHEDULEDSUM=scheduled_hours,
                      SPL_DEP_ID=department_id)
  STAFFPLANNINGRESULTS — Per-employee planned hours (SPS_SPL_ID=plan_id, SPS_EMP_ID=employee_id,
                         SPS_HOURS1=planned_hours)

FIELD OPERATIONS (Mobile)
  CRAFTNOTELOG      — Mobile field activity log (CNL_ORD_ID=order_id, CNL_TIME=timestamp)
  DOCUMENTS         — Document records (DOC_ID, DOC_DGS_ID)
  DOCUMENTGROUPS    — Document group names (DGS_ID, DGS_NAME)

ORDER ASSIGNMENT & ITEMS
  ORDERASSIGNEDEMPLOYEES — Employees assigned to an order
                           OAE_ORD_ID=order_id, OAE_EMP_ID=employee_id, OAE_PRJ_ID=project_id
                           (~397,388 rows — OAE_EMP_ID is a different ID space from EMPLOYEES.EMP_ID;
                            do NOT join to EMPLOYEES. Use OAE_EMP_ID as a numeric identifier.)
  ORDERITEMS        — Line items per order (ORI_ID, ORI_ORD_ID=order_id,
                      ORI_NAME=item_description, ORI_DESCRIPTION=detail_text,
                      ORI_MAT_ID→MATROOT.MAT_ID — use to check if a material/product
                      already exists in any order)
  USERS             — System users / employees with login
                      USR_ID, USR_USERNAME, USR_FIRSTNAME, USR_LASTNAME,
                      USR_EMAIL, USR_ROLE, USR_FUNCTION
  ORDERRESPONSIBILITYS — Role assignments per order
                         ORB_ORD_ID=order_id, ORB_RSB_ID→RESPONSIBILITYS.RSB_ID (role name),
                         ORB_USR_ID→USERS.USR_ID

  NOTE: CUSTOMERENQUIRY (quotation table) has 0 rows — no quotation data is stored.
        For "duplicate offer" checks, search ORDERITEMS.ORI_NAME or ORI_MAT_ID instead.

CUSTOMERS & PROJECTS
  CUSTOMER          — Customer master (~rows with CUS_ID as PK)
                      CUS_ID=customer_id, CUS_ADA_ID→ADDRESSDATA.ADA_ID (customer name/address)
                      Link to orders: ORDERS.ORD_CUS_ID = CUSTOMER.CUS_ID
  ADDRESSDATA       — Name and address records (ADA_ID=address_id)
                      ADA_NAME1=company_or_person_name, ADA_NAME2=name_line_2,
                      ADA_AZP_ID→ADRZIP.AZP_ID, ADA_ACO_ID→ADRCOUNTRIES.ACO_ID
  ADRZIP            — Zip/city lookup (AZP_ID, AZP_ZIP, AZP_CITY, AZP_ACO_ID)
  ADRCOUNTRIES      — Country lookup (ACO_ID, ACO_NAME, ACO_SHORTNAME)
  PROJECTSROOT      — Project records (PRJ_ID=project_id, PRJ_CUS_ID=customer_id,
                      PRJ_NR=project_number, PRJ_CREATIONDATE, PRJ_ARCHIVINGDATE,
                      PRJ_PRS_ID→PROJECTSTATUS.PRS_ID)
  PROJECTSTATUS     — Project status lookup (PRS_ID, PRS_NAME)

  Key join chain for "customer name + orders":
    CUSTOMER c → ADDRESSDATA a ON a.ADA_ID = c.CUS_ADA_ID  → a.ADA_NAME1 is the customer name
    CUSTOMER c → ORDERS o ON o.ORD_CUS_ID = c.CUS_ID

FINANCIAL ANALYSIS (Order-level P&L and Cost Centers)
  ORDERCALCULATIONS — Financial snapshot per order (~45,802 rows)
                      ORC_ID=calc_id, ORC_ORD_ID=order_id (FK→ORDERS.ORD_ID),
                      ORC_ADA_ID→ADDRESSDATA.ADA_ID (customer name, same as invoice)
                      ORC_DATE=calc_date
                      ORC_PRE_COSTGROSSTOTAL=estimated_gross_cost
                      ORC_POST_LABOURCOSTS=actual_labour_costs
                      ORC_POST_MATERIALCOSTS=actual_material_costs
                      ORC_POST_OWNCOSTS=total_actual_own_costs
                      ORC_SUM_CUSTOMERINVOICE_GROSS=total_invoiced_gross
                      ORC_PRE_PROFITMARGINSUM=estimated_profit_margin
                      ORC_POST_PROFITMARGINSUM=actual_profit_margin (negative = loss order)
                      TIMERECORDS.TIR_ORC_ID → ORDERCALCULATIONS.ORC_ID (link hours to order)
                      WORK-EFFORT PER ORDER + CUSTOMER: JOIN TIMERECORDS tir ON tir.TIR_ORC_ID = orc.ORC_ID,
                        then JOIN ADDRESSDATA ada ON ada.ADA_ID = orc.ORC_ADA_ID
                      !! DOUBLE-ROW WARNING !!
                      Each order has TWO ORC rows per calc run: one where ORC_SUM_CUSTOMERINVOICE_GROSS
                      is filled and one where it is NULL. ORC_POST_PROFITMARGINSUM is set to the SAME
                      value in BOTH rows. Summing without a filter doubles every profit figure.
                      ALWAYS add WHERE ORC_SUM_CUSTOMERINVOICE_GROSS IS NOT NULL when aggregating
                      ORC_POST_PROFITMARGINSUM, ORC_POST_LABOURCOSTS, ORC_POST_MATERIALCOSTS,
                      or ORC_POST_OWNCOSTS to avoid double-counting.

  PROFITANALYSIS    — Pre-computed P&L snapshots (~120,400 rows, multiple runs per order)
                      PRA_ID=analysis_id, PRA_PRR_ID→PROFITANALYSISRUN.PRR_ID (run/period)
                      PRA_TYPE: 1=total run, 3=order-level, 4=customer-level, 5=cost-centre
                      PRA_NAME=entity_name (customer or order name), PRA_NR=order_number
                      PRA_INVOICESUM=invoiced_net, PRA_INVOICEYIELD=revenue_minus_owncosts (margin)
                      PRA_LABOURCOSTS=labour, PRA_MATERIALCOSTS=material, PRA_OWNCOSTS=total_cost
                      PRA_TIMETOTAL=hours_worked, PRA_PAYMENTYIELD=payment_margin
                      USE LATEST RUN: filter on MAX(PRA_PRR_ID) subquery, or use PRR_ID = (SELECT MAX(PRR_ID) FROM PROFITANALYSISRUN)
                      NEGATIVE MARGIN ORDERS: WHERE PRA_TYPE = 3 AND PRA_INVOICEYIELD < 0
                        AND PRA_PRR_ID = (SELECT MAX(PRR_ID) FROM PROFITANALYSISRUN)
  COSTCENTER        — Cost centre master (COC_ID=cc_id, COC_NAME=name)
  SUPPLIERINVOICEPOS — Supplier invoice line items (SIP_ID, SIP_SIN_ID=invoice_id,
                       SIP_COC_ID=cost_center_id, SIP_TOTALPRICE=line_total,
                       SIP_QUANTITY=qty, SIP_MAT_ID=material_id)
                       Join: SIP_COC_ID = COSTCENTER.COC_ID

MATERIALS
  MATERIALUSED      — Material usage sessions (MTU_ID, MTU_DATE=date, MTU_SUM_COST=total_cost)
  MATERIALUSEDITEMS — Line items per session (MUI_ID, MUI_MTU_ID=session_id,
                      MUI_MAT_ID=material_id, MUI_TOTALPRICE=line_total, MUI_QUANTITY=qty)
  MATROOT           — Material master (MAT_ID, MAT_NAME=material_name, MAT_MGR_ID→MATGROUP)
  MATGROUP          — Material group (MGR_ID, MGR_MTY_ID→MATERIALTYPE)
  MATERIALTYPE      — Material type lookup (MTY_ID, MTY_NAME=type_name)

  Key join chain for "material cost by type":
    MATERIALUSEDITEMS mui → MATERIALUSED mtu ON mtu.MTU_ID = mui.MUI_MTU_ID
    mui → MATROOT mr ON mr.MAT_ID = mui.MUI_MAT_ID
    mr → MATGROUP mg ON mg.MGR_ID = mr.MAT_MGR_ID
    mg → MATERIALTYPE mty ON mty.MTY_ID = mg.MGR_MTY_ID

CUSTOMERINVOICE amount columns:
  CIN_GROSSPRICE       = gross invoice amount (including VAT)
  CIN_NETAMOUNT        = net amount
  CIN_PAYEDAMOUNT      = amount paid
  CIN_OUTSTANDINGAMOUNT = remaining outstanding amount

DATE ARITHMETIC in Firebird:
  Days between dates  : DATEDIFF(DAY, start_date, end_date)
  Minutes between times: DATEDIFF(MINUTE, start_time, end_time)
  Row limiting        : SELECT FIRST 10 col FROM table  (NOT LIMIT 10)
  Current date        : CURRENT_DATE
  No CTEs             : use subqueries instead of WITH ... AS (...)
  EXTRACT(YEAR FROM date_col) — extract year from date
  EXTRACT(MONTH FROM date_col) — extract month
""".strip()

_GB_PM_SQL_GROUNDING: Dict[str, str] = {
    "pm_client_b_order_lifecycle": """
## SQL Grounding — Order State Machine (pm_client_b_order_lifecycle) [Firebird]
Case ID: ORD_ID   Anchor: ORDERS   State log: ORDERSCHANGELOG

!! TABLE DISAMBIGUATION !!
"Auftragsabwicklung", "Auftrag", "order lifecycle", "Ordersverarbeitung", "Auftragsworkflow"
ALL refer to the ORDERS table (customer orders). NEVER use ORDERINGS for these questions —
ORDERINGS is the procurement/purchasing table (Bestellungen), not customer orders.

Activities:
  'Order Created'       →  ORDERS.ORD_CREATIONDATE
  'Status: {name}'      →  ORDERSCHANGELOG.OCL_TIMESTAMP  (decoded via ORDERSTATUS.ORS_NAME)
  'Type: old → new'     →  ORDERSCHANGELOG.OCL_TIMESTAMP  (decoded via ORDERTYPES.ORT_DISPLAYNAME)
  'Order Archived'      →  ORDERS.ORD_ARCHIVINGDATE

── Count orders by current status ──
  SELECT FIRST 10 os.ORS_NAME AS status, COUNT(*) AS n
  FROM ORDERSCHANGELOG ocl
  JOIN ORDERSTATUS os ON os.ORS_ID = ocl.OCL_ORS_ID_NEW
  WHERE ocl.OCL_ORD_ID IS NOT NULL
  GROUP BY os.ORS_NAME ORDER BY n DESC

── Most common status transitions (häufigste Statusübergänge) ──
CANONICAL QUERY — for "häufigste Statusübergänge", "Statuswechsel im Auftragsworkflow",
"was sind die häufigsten Übergänge", "wie lange dauern Statuswechsel":
  SELECT FIRST 15
    COALESCE(os_old.ORS_NAME, 'Unknown') AS from_status,
    COALESCE(os_new.ORS_NAME, 'Unknown') AS to_status,
    COUNT(*) AS n_transitions
  FROM ORDERSCHANGELOG ocl
  LEFT JOIN ORDERSTATUS os_old ON os_old.ORS_ID = ocl.OCL_ORS_ID_OLD
  LEFT JOIN ORDERSTATUS os_new ON os_new.ORS_ID = ocl.OCL_ORS_ID_NEW
  WHERE ocl.OCL_ORS_ID_OLD IS NOT NULL AND ocl.OCL_ORS_ID_NEW IS NOT NULL
    AND ocl.OCL_ORS_ID_OLD <> ocl.OCL_ORS_ID_NEW
  GROUP BY os_old.ORS_NAME, os_new.ORS_NAME ORDER BY n_transitions DESC

── Unusually long-running orders ──
Process duration = ORD_CREATIONDATE (start) → COALESCE(ORD_ARCHIVINGDATE, CURRENT_DATE) (end).
CANONICAL QUERY — use this exact pattern for "long-running / slow / unusual" order questions:
  SELECT FIRST 15
    ord.ORD_ID,
    ord.ORD_CREATIONDATE                                                                   AS created_date,
    ord.ORD_ARCHIVINGDATE                                                                  AS archived_date,
    DATEDIFF(DAY, ord.ORD_CREATIONDATE, COALESCE(ord.ORD_ARCHIVINGDATE, CURRENT_DATE))    AS duration_days
  FROM ORDERS ord
  WHERE ord.ORD_CREATIONDATE IS NOT NULL
    AND ord.ORD_CREATIONDATE > '2022-01-01'
    AND DATEDIFF(DAY, ord.ORD_CREATIONDATE, COALESCE(ord.ORD_ARCHIVINGDATE, CURRENT_DATE)) >
        (SELECT 2 * AVG(DATEDIFF(DAY, ORD_CREATIONDATE, ORD_ARCHIVINGDATE))
         FROM ORDERS
         WHERE ORD_CREATIONDATE IS NOT NULL AND ORD_ARCHIVINGDATE IS NOT NULL
           AND ORD_CREATIONDATE > '2020-01-01')
  ORDER BY duration_days DESC

Note: ORD_ARCHIVINGDATE = NULL means the order is still open. These are included via COALESCE.
""".strip(),

    "pm_client_b_ar_invoice": """
## SQL Grounding — AR Invoice Lifecycle with Dunning (pm_client_b_ar_invoice) [Firebird]
Case ID: CIN_ID   Anchor: CUSTOMERINVOICE

Activities per invoice:
  'Invoice Drafted'             →  CIN_CREATED        (drafting timestamp)
  'Invoice Issued'              →  CIN_INVOICEDATE    ← USE as process start date
  'Cash Discount 1/2/3 Window' →  CIN_CASHDISCOUNTDATE1 / CIN_CASHDISCOUNTDATE2 / CIN_CASHDISCOUNTDATE3
  'Payment Due'                 →  CIN_AD_DATE
  'Final Payment Due'           →  CIN_AD_DATE2
  'Value Date'                  →  CIN_VALUTADATE
  'Payment Received'            →  CUSTOMERPAYMENTS.CPA_DATE  (join CPA_CIN_ID = CIN_ID)
  'Invoice Closed'              →  CIN_CLOSEDATE      ← USE as process end date
  'Dunning Level N'             →  CUST_INV_REMINDS.CRI_DATE  (join CRI_CIN_ID = CIN_ID)

PAYMENT STATUS:
  CORRECT open invoice filter : WHERE CIN_CLOSEDATE IS NULL  (~224 open invoices)
  CIN_DATEOFPAYMENT            : set on the invoice row directly but may be missing a
                                 corresponding CUSTOMERPAYMENTS record (data inconsistency).
                                 Do NOT rely on it alone for open/closed status.
  Truly open (no close AND no payment record):
    WHERE CIN_CLOSEDATE IS NULL
      AND NOT EXISTS (SELECT 1 FROM CUSTOMERPAYMENTS cp WHERE cp.CPA_CIN_ID = CIN_ID)
  Average payment cycle (CIN_INVOICEDATE → CPA_DATE): ~20 days

── Unusually long-running invoices (duration > 2× avg of closed invoices) ──
Use CIN_INVOICEDATE as start, COALESCE(CIN_CLOSEDATE, CURRENT_DATE) as end.
Firebird does not support CTEs — use a subquery for the average:
  SELECT FIRST 10
    cin.CIN_ID,
    cin.CIN_INVOICEDATE                                                      AS invoice_date,
    cin.CIN_CLOSEDATE                                                         AS close_date,
    DATEDIFF(DAY, cin.CIN_INVOICEDATE, COALESCE(cin.CIN_CLOSEDATE, CURRENT_DATE)) AS duration_days
  FROM CUSTOMERINVOICE cin
  WHERE cin.CIN_INVOICEDATE IS NOT NULL
    AND cin.CIN_INVOICEDATE > '2017-01-01'
    AND DATEDIFF(DAY, cin.CIN_INVOICEDATE, COALESCE(cin.CIN_CLOSEDATE, CURRENT_DATE)) >
        (SELECT 2 * AVG(DATEDIFF(DAY, CIN_INVOICEDATE, CIN_CLOSEDATE))
         FROM CUSTOMERINVOICE
         WHERE CIN_INVOICEDATE IS NOT NULL AND CIN_CLOSEDATE IS NOT NULL
           AND CIN_INVOICEDATE > '2017-01-01')
  ORDER BY duration_days DESC

── Open invoices (not yet closed) ──
  SELECT FIRST 20 CIN_ID, CIN_INVOICEDATE, CIN_AD_DATE,
         DATEDIFF(DAY, CIN_INVOICEDATE, CURRENT_DATE) AS days_outstanding
  FROM CUSTOMERINVOICE
  WHERE CIN_CLOSEDATE IS NULL AND CIN_INVOICEDATE IS NOT NULL
    AND CIN_INVOICEDATE > '2017-01-01'
  ORDER BY days_outstanding DESC

── Average days from invoice issued to actual payment ──
  SELECT CAST(AVG(DATEDIFF(DAY, ci.CIN_INVOICEDATE, cp.CPA_DATE)) AS NUMERIC(10,1)) AS avg_days_to_pay,
         COUNT(*) AS n_invoices
  FROM CUSTOMERINVOICE ci
  JOIN CUSTOMERPAYMENTS cp ON cp.CPA_CIN_ID = ci.CIN_ID
  WHERE ci.CIN_INVOICEDATE IS NOT NULL AND cp.CPA_DATE IS NOT NULL
    AND ci.CIN_INVOICEDATE > '2020-01-01'

── Dunning escalation count ──
  SELECT rd.REM_SEQUENCE AS dunning_level, COUNT(*) AS n
  FROM CUST_INV_REMINDS cri
  JOIN REMINDERDEF rd ON rd.REM_ID = cri.CRI_REM_ID
  GROUP BY rd.REM_SEQUENCE ORDER BY dunning_level
""".strip(),

    "pm_client_b_ap_invoice": """
## SQL Grounding — AP Invoice Lifecycle with Skonto (pm_client_b_ap_invoice) [Firebird]
Case ID: SIN_ID   Anchor: SUPPLIERINVOICE

Activities per supplier invoice:
  'Supplier Invoice Received'  →  SIN_INBOXDATE
  'Invoice Booked'             →  SIN_INVOICEDATE
  'Skonto Window 1/2/3 Closes' →  SIN_CASHDISCOUNTDATE1 / CD2 / CD3
  'Payment Due'                →  SIN_AD_DATE
  'Final Payment Due'          →  SIN_AD_DATE2
  'Value Date'                 →  SIN_VALUTADATE
  'Payment Released'           →  SUPPLIERPAYMENTS.SPA_DATE  (join SPA_SIN_ID = SIN_ID)

── Average payment cycle (received → paid) ──
  SELECT CAST(AVG(DATEDIFF(DAY, si.SIN_INBOXDATE, sp.SPA_DATE)) AS NUMERIC(10,1)) AS avg_days_to_pay,
         COUNT(*) AS n
  FROM SUPPLIERINVOICE si
  JOIN SUPPLIERPAYMENTS sp ON sp.SPA_SIN_ID = si.SIN_ID
  WHERE si.SIN_INBOXDATE IS NOT NULL AND sp.SPA_DATE IS NOT NULL
    AND si.SIN_INBOXDATE > '2020-01-01'

── Invoices still unpaid (no payment record) ──
  SELECT COUNT(*) AS unpaid FROM SUPPLIERINVOICE si
  WHERE NOT EXISTS (SELECT 1 FROM SUPPLIERPAYMENTS sp WHERE sp.SPA_SIN_ID = si.SIN_ID)
    AND si.SIN_INBOXDATE > '2020-01-01'
""".strip(),

    "pm_client_b_procurement": """
## SQL Grounding — Procurement Chain PO→GR→Pay (pm_client_b_procurement) [Firebird]
Case ID: ONS_ID   Anchor: ORDERINGS
Join key for invoices: SUPPLIERINVOICE.SIN_ORDER_ONS_NR = ORDERINGS.ONS_NR (text match)

Activities per PO:
  'PO Created'                  →  ORDERINGS.ONS_CREATIONDATE
  'Quotation Received'          →  ORDERINGS.ONS_QUOTATIONDATE
  'Delivery Requested'          →  ORDERINGS.ONS_DELIVERYDATEREQ
  'Delivery Promised'           →  ORDERINGS.ONS_DELIVERYDATEGIV
  'Delivery Recorded on PO'     →  ORDERINGS.ONS_DELIVERYDATE
  'Goods Received in Stock'     →  STOCKTRACKING.STR_DATE  (join STR_ONS_ID = ONS_ID)
  'Supplier Invoice Received'   →  SUPPLIERINVOICE.SIN_INBOXDATE  (join via ONS_NR)
  'Supplier Paid'               →  SUPPLIERPAYMENTS.SPA_DATE  (join via SIN_ID)

── Average lead time: PO created → goods received ──
  SELECT CAST(AVG(DATEDIFF(DAY, o.ONS_CREATIONDATE, s.STR_DATE)) AS NUMERIC(10,1)) AS avg_lead_days,
         COUNT(*) AS n_pos
  FROM ORDERINGS o
  JOIN STOCKTRACKING s ON s.STR_ONS_ID = o.ONS_ID
  WHERE o.ONS_CREATIONDATE IS NOT NULL AND s.STR_DATE IS NOT NULL
    AND o.ONS_CREATIONDATE > '2020-01-01'

── POs with late delivery (actual > promised) ──
  SELECT FIRST 20 ONS_ID, ONS_NR, ONS_DELIVERYDATEGIV AS promised, ONS_DELIVERYDATE AS actual,
         DATEDIFF(DAY, ONS_DELIVERYDATEGIV, ONS_DELIVERYDATE) AS delay_days
  FROM ORDERINGS
  WHERE ONS_DELIVERYDATEGIV IS NOT NULL AND ONS_DELIVERYDATE IS NOT NULL
    AND ONS_DELIVERYDATE > ONS_DELIVERYDATEGIV
  ORDER BY delay_days DESC
""".strip(),

    "pm_client_b_workforce": """
## SQL Grounding — Workforce Daily Time Tracking (pm_client_b_workforce) [Firebird]
Case ID: emp{EMP_ID}-{date}   Anchors: TIMERECORDS + TIMEEMPLOYEE + ACTIVITIES

Activities per shift:
  'Shift Started'    →  synthetic (earliest booking of the day − 1 second)
  '{AVT_NAME}'       →  ACTIVITIES.AVT_NAME  (e.g. "Montage", "Fahrt", "Pause")
  '{AVT_NAME} (end)' →  end timestamp of that activity
  'Shift Ended'      →  synthetic (latest booking of the day + 1 second)

── Total hours per employee (count of bookings as proxy) ──
  SELECT FIRST 10 te.TEM_EMP_ID AS employee_id,
         COUNT(*) AS total_bookings,
         COUNT(DISTINCT te.TEM_DATE) AS days_worked
  FROM TIMERECORDS tr
  JOIN TIMEEMPLOYEE te ON te.TEM_ID = tr.TIR_TEM_ID
  WHERE te.TEM_DATE IS NOT NULL AND te.TEM_DATE > '2020-01-01'
  GROUP BY te.TEM_EMP_ID ORDER BY total_bookings DESC

── Most common activities ──
  SELECT FIRST 10 avt.AVT_NAME AS activity, COUNT(*) AS n
  FROM TIMERECORDS tr
  JOIN ACTIVITIES avt ON avt.AVT_ID = tr.TIR_AVT_ID
  WHERE tr.TIR_AVT_ID IS NOT NULL
  GROUP BY avt.AVT_NAME ORDER BY n DESC

── Employee name lookup ──
  SELECT FIRST 20 EMP_ID, EMP_FIRSTNAME, EMP_LASTNAME FROM EMPLOYEES ORDER BY EMP_LASTNAME
""".strip(),

    "pm_client_b_field_craftsman": """
## SQL Grounding — Mobile Field Activity CraftNote (pm_client_b_field_craftsman) [Firebird]
Case ID: ORD_ID   Anchor: CRAFTNOTELOG
Activity = DOCUMENTGROUPS.DGS_NAME + OK/Skipped/Mixed qualifier

── Most-touched document groups on site ──
  SELECT FIRST 10 dgs.DGS_NAME AS doc_group,
         COUNT(*) AS field_events,
         SUM(cnl.CNL_TIMES_OK) AS ok_count,
         SUM(cnl.CNL_TIMES_SKIPPED) AS skip_count
  FROM CRAFTNOTELOG cnl
  JOIN DOCUMENTS doc ON doc.DOC_ID = cnl.CNL_DOC_ID
  JOIN DOCUMENTGROUPS dgs ON dgs.DGS_ID = doc.DOC_DGS_ID
  WHERE cnl.CNL_TIME > '2022-01-01'
  GROUP BY dgs.DGS_NAME ORDER BY field_events DESC

── Orders with highest skip rate ──
  SELECT FIRST 10 cnl.CNL_ORD_ID AS order_id,
         SUM(cnl.CNL_TIMES_SKIPPED) AS total_skipped,
         SUM(cnl.CNL_TIMES_OK) AS total_ok
  FROM CRAFTNOTELOG cnl
  WHERE cnl.CNL_TIME > '2022-01-01' AND cnl.CNL_ORD_ID IS NOT NULL
  GROUP BY cnl.CNL_ORD_ID ORDER BY total_skipped DESC
""".strip(),

    "pm_client_b_delivery_billing": """
## SQL Grounding — Delivery → Invoice → Payment per Order (pm_client_b_delivery_billing) [Firebird]
Case ID: ORD_ID   Anchors: ORDERS, DELIVERYNOTES, CUSTOMERINVOICE, CUSTOMERPAYMENTS

Activities per order:
  'Order Created'              →  ORDERS.ORD_CREATIONDATE
  'Order Confirmed'            →  ORDERS.ORD_AD_DATE
  'Delivery Note Issued'       →  DELIVERYNOTES.DNO_DATE  (join via DELIVERYNOTEITEMS.DNI_ORD_ID)
  'Goods Receipt Confirmed'    →  DELIVERYNOTES.DNO_RECEIPTDATE
  'Invoice — {type}'           →  CUSTOMERINVOICE.CIN_INVOICEDATE  (join via CUSTOMERINVOICEPOS)
  'Customer Payment Received'  →  CUSTOMERPAYMENTS.CPA_DATE  (join via CUSTOMERINVOICEPOS)
  'Order Archived'             →  ORDERS.ORD_ARCHIVINGDATE

── Orders not yet invoiced ──
  SELECT COUNT(*) AS n FROM ORDERS o
  WHERE o.ORD_INVOICEDATE IS NULL AND o.ORD_CREATIONDATE > '2020-01-01'

── Average days from order confirmed to payment ──
  SELECT CAST(AVG(DATEDIFF(DAY, o.ORD_AD_DATE, cp.CPA_DATE)) AS NUMERIC(10,1)) AS avg_days,
         COUNT(*) AS n
  FROM ORDERS o
  JOIN CUSTOMERINVOICEPOS cip ON cip.CIP_ORD_ID = o.ORD_ID
  JOIN CUSTOMERPAYMENTS cp ON cp.CPA_CIN_ID = cip.CIP_CIN_ID
  WHERE o.ORD_AD_DATE IS NOT NULL AND cp.CPA_DATE IS NOT NULL
    AND o.ORD_CREATIONDATE > '2020-01-01'
""".strip(),

    # ── BI Sub-tab groundings (Finance, Clients, Coworkers, Materials) ──────────
    "bi_gb_finance": """
## SQL Grounding — Finance BI Sub-tab (Client B) [Firebird]
Covers: AR invoices, AP invoices, labour cost (CCR), revenue vs cost, cost centres.

Key column aliases:
  CIN_GROSSPRICE       = gross invoice amount (AR)
  CIN_OUTSTANDINGAMOUNT = outstanding amount (AR)
  SIN_INVOICEDATE      = supplier invoice book date (AP)

── Total invoiced gross by year/month (AR) ──
  SELECT EXTRACT(YEAR FROM CIN_INVOICEDATE) AS yr,
         EXTRACT(MONTH FROM CIN_INVOICEDATE) AS mo,
         COUNT(*) AS invoice_count,
         CAST(SUM(CIN_GROSSPRICE) AS NUMERIC(14,2)) AS total_gross,
         CAST(SUM(CIN_OUTSTANDINGAMOUNT) AS NUMERIC(14,2)) AS outstanding
  FROM CUSTOMERINVOICE
  WHERE CIN_INVOICEDATE IS NOT NULL AND CIN_INVOICEDATE > '2020-01-01'
  GROUP BY EXTRACT(YEAR FROM CIN_INVOICEDATE), EXTRACT(MONTH FROM CIN_INVOICEDATE)
  ORDER BY yr DESC, mo DESC

── Open (unpaid) AR invoices — total outstanding ──
  SELECT COUNT(*) AS open_invoices,
         CAST(SUM(CIN_GROSSPRICE) AS NUMERIC(14,2)) AS total_gross,
         CAST(SUM(CIN_OUTSTANDINGAMOUNT) AS NUMERIC(14,2)) AS total_outstanding
  FROM CUSTOMERINVOICE
  WHERE CIN_CLOSEDATE IS NULL AND CIN_INVOICEDATE IS NOT NULL
    AND CIN_INVOICEDATE > '2020-01-01'

── AP supplier invoice totals by month ──
  SELECT EXTRACT(YEAR FROM SIN_INVOICEDATE) AS yr,
         EXTRACT(MONTH FROM SIN_INVOICEDATE) AS mo,
         COUNT(*) AS invoice_count,
         CAST(SUM(SIN_GROSSAMOUNT) AS NUMERIC(14,2)) AS total_gross
  FROM SUPPLIERINVOICE
  WHERE SIN_INVOICEDATE IS NOT NULL AND SIN_INVOICEDATE > '2020-01-01'
  GROUP BY EXTRACT(YEAR FROM SIN_INVOICEDATE), EXTRACT(MONTH FROM SIN_INVOICEDATE)
  ORDER BY yr DESC, mo DESC

── Top cost centres by supplier invoice volume ──
  SELECT FIRST 15 cc.COC_NAME AS cost_centre,
         COUNT(*) AS line_items,
         CAST(SUM(sip.SIP_TOTALPRICE) AS NUMERIC(14,2)) AS total_cost
  FROM SUPPLIERINVOICEPOS sip
  LEFT JOIN COSTCENTER cc ON cc.COC_ID = sip.SIP_COC_ID
  JOIN SUPPLIERINVOICE sin ON sin.SIN_ID = sip.SIP_SIN_ID
  WHERE sin.SIN_INVOICEDATE IS NOT NULL AND sin.SIN_INVOICEDATE > '2020-01-01'
  GROUP BY cc.COC_NAME ORDER BY total_cost DESC

── Labour cost from time records (hours × rate proxy) ──
  SELECT EXTRACT(YEAR FROM tem.TEM_DATE) AS yr,
         EXTRACT(MONTH FROM tem.TEM_DATE) AS mo,
         COUNT(*) AS booking_count,
         CAST(SUM(DATEDIFF(MINUTE, tir.TIR_FROM_TIME, tir.TIR_TO_TIME)) / 60.0 AS NUMERIC(10,2)) AS total_hours
  FROM TIMERECORDS tir
  JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
  WHERE tir.TIR_FROM_TIME IS NOT NULL AND tir.TIR_TO_TIME IS NOT NULL
    AND tem.TEM_DATE IS NOT NULL AND tem.TEM_DATE > '2020-01-01'
  GROUP BY EXTRACT(YEAR FROM tem.TEM_DATE), EXTRACT(MONTH FROM tem.TEM_DATE)
  ORDER BY yr DESC, mo DESC

NOTE: SUPPLIERINVOICE may not have SIN_GROSSAMOUNT — check available columns first.
If SIN_GROSSAMOUNT is not found, use SIP_TOTALPRICE aggregated from SUPPLIERINVOICEPOS.
""".strip(),

    "bi_gb_clients": """
## SQL Grounding — Clients & Projects BI Sub-tab (Client B) [Firebird]
Covers: customer analysis, top customers, order distribution, project status.

Key joins:
  CUSTOMER.CUS_ID → ORDERS.ORD_CUS_ID   (customer → orders)
  CUSTOMER.CUS_ADA_ID → ADDRESSDATA.ADA_ID  (customer name: ADA_NAME1)
  CUSTOMER.CUS_ID → PROJECTSROOT.PRJ_CUS_ID (customer → projects)
  ADDRESSDATA.ADA_AZP_ID → ADRZIP.AZP_ID   (zip/city)
  ADRZIP.AZP_ACO_ID → ADRCOUNTRIES.ACO_ID  (country)
  PROJECTSROOT.PRJ_PRS_ID → PROJECTSTATUS.PRS_ID  (project status name)
  ORDERS.ORD_ORS_ID → ORDERSTATUS.ORS_ID   (order status name — if column exists)

── Top customers by order count ──
  SELECT FIRST 20 a.ADA_NAME1 AS customer, COUNT(DISTINCT o.ORD_ID) AS order_count
  FROM CUSTOMER c
  JOIN ADDRESSDATA a ON a.ADA_ID = c.CUS_ADA_ID
  LEFT JOIN ORDERS o ON o.ORD_CUS_ID = c.CUS_ID
  WHERE o.ORD_CREATIONDATE IS NOT NULL AND o.ORD_CREATIONDATE > '2018-01-01'
  GROUP BY a.ADA_NAME1 ORDER BY order_count DESC

── Active customers with orders this year ──
  SELECT COUNT(DISTINCT c.CUS_ID) AS active_clients,
         COUNT(DISTINCT o.ORD_ID) AS total_orders
  FROM CUSTOMER c
  JOIN ORDERS o ON o.ORD_CUS_ID = c.CUS_ID
  WHERE o.ORD_CREATIONDATE > '2024-01-01'

── Orders by status ──
  SELECT FIRST 10 os.ORS_NAME AS status, COUNT(*) AS n
  FROM ORDERS o
  LEFT JOIN ORDERSTATUS os ON os.ORS_ID = o.ORD_ORS_ID
  WHERE o.ORD_CREATIONDATE > '2020-01-01'
  GROUP BY os.ORS_NAME ORDER BY n DESC

── Projects by status ──
  SELECT FIRST 10 ps.PRS_NAME AS status, COUNT(*) AS n
  FROM PROJECTSROOT prj
  LEFT JOIN PROJECTSTATUS ps ON ps.PRS_ID = prj.PRJ_PRS_ID
  WHERE prj.PRJ_CREATIONDATE IS NOT NULL
  GROUP BY ps.PRS_NAME ORDER BY n DESC

── Gross margin per order (from ORDERCALCULATIONS) ──
  SELECT FIRST 15 o.ORD_ID,
         orc.ORC_SUM_CUSTOMERINVOICE_GROSS AS invoiced_gross,
         orc.ORC_PRE_PROFITMARGINSUM AS estimated_margin,
         orc.ORC_POST_PROFITMARGINSUM AS actual_margin
  FROM ORDERS o
  JOIN ORDERCALCULATIONS orc ON orc.ORC_ORD_ID = o.ORD_ID
  WHERE o.ORD_CREATIONDATE > '2022-01-01'
    AND orc.ORC_SUM_CUSTOMERINVOICE_GROSS IS NOT NULL
  ORDER BY invoiced_gross DESC

── Orders inactive for N days (no status change) ──
CANONICAL QUERY — for "Aufträge seit mehr als 90 Tagen offen ohne Statuswechsel",
"welche Aufträge haben keinen Statuswechsel gehabt", "stale orders", "open orders no change":
  SELECT FIRST 20
    o.ORD_ID,
    MAX(ocl.OCL_TIMESTAMP) AS last_change,
    DATEDIFF(DAY, MAX(ocl.OCL_TIMESTAMP), CURRENT_DATE) AS days_inactive
  FROM ORDERS o
  JOIN ORDERSCHANGELOG ocl ON ocl.OCL_ORD_ID = o.ORD_ID
  WHERE o.ORD_ARCHIVINGDATE IS NULL
  GROUP BY o.ORD_ID
  HAVING DATEDIFF(DAY, MAX(ocl.OCL_TIMESTAMP), CURRENT_DATE) > 90
  ORDER BY days_inactive DESC

NOTE: No project manager name available — ORDERRESPONSIBILITYS and ORDERASSIGNEDEMPLOYEES
have no readable name data. Return assigned employee ID (OAE_EMP_ID) as a proxy if asked.

── Total work effort per order and per customer ──
Per order (via TIR_ORC_ID → ORDERCALCULATIONS → ORDERS):
  SELECT FIRST 20 o.ORD_ID,
         CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS total_hours,
         CAST(SUM(tir.TIR_LABOURCOSTS) AS NUMERIC(12,2)) AS total_labour_cost
  FROM TIMERECORDS tir
  JOIN ORDERCALCULATIONS orc ON orc.ORC_ID = tir.TIR_ORC_ID
  JOIN ORDERS o ON o.ORD_ID = orc.ORC_ORD_ID
  WHERE tir.TIR_VALUE IS NOT NULL
  GROUP BY o.ORD_ID ORDER BY total_hours DESC

Per customer (extend with CUSTOMER → ADDRESSDATA):
  SELECT FIRST 20 a.ADA_NAME1 AS customer,
         COUNT(DISTINCT o.ORD_ID) AS orders,
         CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS total_hours,
         CAST(SUM(tir.TIR_LABOURCOSTS) AS NUMERIC(12,2)) AS total_cost
  FROM TIMERECORDS tir
  JOIN ORDERCALCULATIONS orc ON orc.ORC_ID = tir.TIR_ORC_ID
  JOIN ORDERS o ON o.ORD_ID = orc.ORC_ORD_ID
  JOIN CUSTOMER c ON c.CUS_ID = o.ORD_CUS_ID
  JOIN ADDRESSDATA a ON a.ADA_ID = c.CUS_ADA_ID
  WHERE tir.TIR_VALUE IS NOT NULL AND o.ORD_CREATIONDATE > '2020-01-01'
  GROUP BY a.ADA_NAME1 ORDER BY total_hours DESC

── Detect negative revenue / loss-making orders ──
  SELECT FIRST 20 o.ORD_ID, o.ORD_CREATIONDATE,
         CAST(orc.ORC_SUM_CUSTOMERINVOICE_GROSS AS NUMERIC(12,2)) AS invoiced_gross,
         CAST(orc.ORC_POST_PROFITMARGINSUM AS NUMERIC(12,2)) AS actual_margin
  FROM ORDERCALCULATIONS orc
  JOIN ORDERS o ON o.ORD_ID = orc.ORC_ORD_ID
  WHERE orc.ORC_POST_PROFITMARGINSUM IS NOT NULL
    AND orc.ORC_POST_PROFITMARGINSUM < 0
    AND o.ORD_CREATIONDATE > '2020-01-01'
  ORDER BY orc.ORC_POST_PROFITMARGINSUM ASC

── Check if a product/material exists in existing orders (duplicate offer check) ──
Replace %search_term% with the product name or material to search:
  SELECT FIRST 20 o.ORD_ID, o.ORD_CREATIONDATE,
         ori.ORI_NAME AS item_description, mr.MAT_NAME AS material
  FROM ORDERITEMS ori
  JOIN ORDERS o ON o.ORD_ID = ori.ORI_ORD_ID
  LEFT JOIN MATROOT mr ON mr.MAT_ID = ori.ORI_MAT_ID
  WHERE UPPER(ori.ORI_NAME) LIKE UPPER('%search_term%')
     OR UPPER(mr.MAT_NAME) LIKE UPPER('%search_term%')
  ORDER BY o.ORD_CREATIONDATE DESC

NOTE: CUSTOMERENQUIRY has 0 rows — quotation-to-order funnel cannot be traced.
      Use ORDERITEMS search above as the best available substitute for duplicate checks.
NOTE: ORDERS.ORD_ORS_ID may not exist — use ORDERSCHANGELOG for current status if needed.
""".strip(),

    "bi_gb_coworkers": """
## SQL Grounding — Coworkers BI Sub-tab (Client B) [Firebird]
Covers: employee time tracking, planned vs actual hours, activity breakdown, labour costs.

Key joins:
  TIMERECORDS.TIR_TEM_ID → TIMEEMPLOYEE.TEM_ID   (for TEM_DATE date dimension)
  TIMERECORDS.TIR_AVT_ID → ACTIVITIES.AVT_ID      (activity name)
  TIMERECORDS.TIR_COC_ID → COSTCENTER.COC_ID      (cost centre)
  STAFFPLANNINGRESULTS.SPS_SPL_ID → STAFFPLANNING.SPL_ID

IMPORTANT: DO NOT join TIMEEMPLOYEE to EMPLOYEES — TEM_EMP_ID does not link to EMPLOYEES.EMP_ID.
Use TEM_EMP_ID as the employee identifier directly (numeric ID).

Key columns:
  TIR_VALUE        = hours worked per booking (use for hours aggregation)
  TIR_LABOURCOSTS  = labour cost per booking in € (use for cost aggregation)

── Labour cost by month ──
  SELECT EXTRACT(YEAR FROM tem.TEM_DATE) AS yr,
         EXTRACT(MONTH FROM tem.TEM_DATE) AS mo,
         COUNT(tir.TIR_ID) AS booking_count,
         COUNT(DISTINCT tir.TIR_TEM_ID) AS employee_count,
         CAST(COALESCE(SUM(tir.TIR_LABOURCOSTS), 0.0) AS NUMERIC(14,2)) AS total_labour_cost
  FROM TIMERECORDS tir
  JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
  LEFT JOIN COSTCENTER cc ON cc.COC_ID = tir.TIR_COC_ID
  WHERE tem.TEM_DATE IS NOT NULL AND tem.TEM_DATE > '2022-01-01'
  GROUP BY EXTRACT(YEAR FROM tem.TEM_DATE), EXTRACT(MONTH FROM tem.TEM_DATE),
           tir.TIR_COC_ID, cc.COC_NAME
  ORDER BY yr, mo

── Hours per employee (use TIR_VALUE, group by TEM_EMP_ID) ──
  SELECT FIRST 20
    tem.TEM_EMP_ID AS employee_id,
    COUNT(*) AS bookings,
    CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS total_hours,
    CAST(SUM(tir.TIR_LABOURCOSTS) AS NUMERIC(12,2)) AS total_cost
  FROM TIMERECORDS tir
  JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
  WHERE tir.TIR_VALUE IS NOT NULL AND tem.TEM_DATE > '2023-01-01'
  GROUP BY tem.TEM_EMP_ID ORDER BY total_hours DESC

── Hours by activity type ──
  SELECT FIRST 15
    a.AVT_NAME AS activity,
    COUNT(*) AS bookings,
    CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS total_hours
  FROM TIMERECORDS tir
  JOIN ACTIVITIES a ON a.AVT_ID = tir.TIR_AVT_ID
  JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
  WHERE tir.TIR_VALUE IS NOT NULL AND tem.TEM_DATE > '2023-01-01'
  GROUP BY a.AVT_NAME ORDER BY total_hours DESC

── Staff planning: planned vs scheduled hours per week ──
  SELECT FIRST 20 spl.SPL_YEAR AS yr, spl.SPL_KW AS calendar_week,
         spl.SPL_CONTINGENTSUM AS planned_capacity, spl.SPL_SCHEDULEDSUM AS scheduled_hours,
         COUNT(DISTINCT sps.SPS_EMP_ID) AS team_size
  FROM STAFFPLANNING spl
  LEFT JOIN STAFFPLANNINGRESULTS sps ON sps.SPS_SPL_ID = spl.SPL_ID
  WHERE spl.SPL_DATE IS NOT NULL AND spl.SPL_DATE > '2023-01-01'
  GROUP BY spl.SPL_YEAR, spl.SPL_KW, spl.SPL_CONTINGENTSUM, spl.SPL_SCHEDULEDSUM
  ORDER BY spl.SPL_DATE DESC
""".strip(),

    "bi_gb_materials": """
## SQL Grounding — Materials BI Sub-tab (Client B) [Firebird]
Covers: material usage cost by type, top materials, monthly usage trends, stock levels.

Key joins:
  MATERIALUSEDITEMS.MUI_MTU_ID → MATERIALUSED.MTU_ID   (items per session)
  MATERIALUSEDITEMS.MUI_MAT_ID → MATROOT.MAT_ID        (material name)
  MATROOT.MAT_MGR_ID → MATGROUP.MGR_ID                 (group)
  MATGROUP.MGR_MTY_ID → MATERIALTYPE.MTY_ID            (type name)

── Total material cost by type ──
  SELECT FIRST 15
    COALESCE(mty.MTY_NAME, 'Unknown') AS material_type,
    COUNT(*) AS line_items,
    CAST(SUM(mui.MUI_TOTALPRICE) AS NUMERIC(14,2)) AS total_cost
  FROM MATERIALUSEDITEMS mui
  JOIN MATERIALUSED mtu ON mtu.MTU_ID = mui.MUI_MTU_ID
  JOIN MATROOT mr ON mr.MAT_ID = mui.MUI_MAT_ID
  LEFT JOIN MATGROUP mg ON mg.MGR_ID = mr.MAT_MGR_ID
  LEFT JOIN MATERIALTYPE mty ON mty.MTY_ID = mg.MGR_MTY_ID
  WHERE mtu.MTU_DATE IS NOT NULL AND mtu.MTU_DATE > '2020-01-01'
  GROUP BY mty.MTY_NAME ORDER BY total_cost DESC

── Top materials by usage cost ──
  SELECT FIRST 20
    mr.MAT_NAME AS material,
    COUNT(*) AS usages,
    CAST(SUM(mui.MUI_TOTALPRICE) AS NUMERIC(14,2)) AS total_cost
  FROM MATERIALUSEDITEMS mui
  JOIN MATROOT mr ON mr.MAT_ID = mui.MUI_MAT_ID
  JOIN MATERIALUSED mtu ON mtu.MTU_ID = mui.MUI_MTU_ID
  WHERE mtu.MTU_DATE IS NOT NULL AND mtu.MTU_DATE > '2020-01-01'
    AND mui.MUI_TOTALPRICE IS NOT NULL
  GROUP BY mr.MAT_NAME ORDER BY total_cost DESC

── Monthly material usage trend ──
  SELECT EXTRACT(YEAR FROM mtu.MTU_DATE) AS yr,
         EXTRACT(MONTH FROM mtu.MTU_DATE) AS mo,
         COUNT(*) AS sessions,
         CAST(SUM(mtu.MTU_SUM_COST) AS NUMERIC(14,2)) AS monthly_cost
  FROM MATERIALUSED mtu
  WHERE mtu.MTU_DATE IS NOT NULL AND mtu.MTU_DATE > '2020-01-01'
  GROUP BY EXTRACT(YEAR FROM mtu.MTU_DATE), EXTRACT(MONTH FROM mtu.MTU_DATE)
  ORDER BY yr, mo
""".strip(),
}


def _client_b_full_context() -> str:
    """Return the Client B-specific always-on context: BI domain map + all
    PM perspective groundings. Used for the TOOL model (PATH A) which has a
    larger effective context due to fewer competing tokens."""
    all_groundings = "\n\n".join(_GB_PM_SQL_GROUNDING.values())
    return f"{_GB_BI_DOMAIN_MAP}\n\n{all_groundings}"


# ─── Keyword → grounding section mapping ─────────────────────────────────────
# Used by _select_client_b_grounding to pick relevant sections only.
_GB_GROUNDING_KEYWORDS: List[tuple] = [
    # (perspective_key, [trigger_keywords])
    ("pm_client_b_ap_invoice",       ["lieferantenrechnung", "lieferanteneingang", "skonto",
                                 "lieferantenzahlung", "lieferant", "ap-rechnung",
                                 "supplier invoice", "kreditoren", "durchlaufzeit lieferant"]),
    ("pm_client_b_procurement",      ["bestelldatum", "bestellung überfällig", "lieferverzögerung",
                                 "lieferung überfällig", "überfällige lieferung",
                                 "bestellungen", "beschaffung", "einkauf",
                                 "lieferverzug", "angefordertes lieferdatum", "lieferdate"]),
    ("pm_client_b_workforce",        ["mitarbeiter", "arbeitsstunden", "lohnkosten",
                                 "gesamtlohnkosten", "stunden gebucht", "monats",
                                 "saisonal", "arbeitszeit"]),
    ("bi_gb_coworkers",        ["mitarbeiter", "stunden", "lohnkosten", "arbeitszeit",
                                 "saisonal", "monatliche arbeit"]),
    ("pm_client_b_field_craftsman",  ["craftsman", "craftnotelog", "außendienst",
                                 "aktivitätsart", "außen", "crafter", "craftnote",
                                 "feldservice", "aus activities"]),
    ("pm_client_b_delivery_billing", ["geliefert aber", "nicht in rechnung gestellt",
                                 "auftragsbestätigung", "zahlungseingang",
                                 "delivery billing", "geliefert", "lieferung"]),
    ("pm_client_b_ar_invoice",       ["kundenrechnung", "debitoren", "mahnung",
                                 "zahlungsverzug", "forderung", "kundenforderung",
                                 "rechnungen", "offene rechnung", "rechnung offen",
                                 "ausstehende rechnung", "unbezahlte rechnung",
                                 "noch offen"]),
    ("pm_client_b_order_lifecycle",  ["statusübergang", "statuswechsel", "auftragsworkflow",
                                 "auftragsstatus", "offen ohne statuswechsel"]),
    ("bi_gb_clients",          ["kunde", "projekt", "kundenprojekt", "auftragsverteilung",
                                 "auftrag", "kundenanalyse"]),
    ("bi_gb_finance",          ["umsatz", "finanzen", "kostenstelle", "revenue",
                                 "gesamterlös", "rechnungsumsatz"]),
    ("bi_gb_materials",        ["material", "materialkosten", "materialverbrauch"]),
]


def _select_client_b_grounding(question: str) -> str:
    """Return a focused Client B grounding for the SQL writer.

    Sending the full 34k context to the SQL writer causes context bloat and
    pushes the model toward NO_SQL. This function selects only the relevant
    perspective sections (domain map + at most 3 matched sections), keeping
    the SQL-writer context compact and focused.
    """
    q = question.lower()
    sections: List[str] = [_GB_BI_DOMAIN_MAP]
    added_keys: set = set()

    for key, keywords in _GB_GROUNDING_KEYWORDS:
        if any(kw in q for kw in keywords):
            if key not in added_keys and key in _GB_PM_SQL_GROUNDING:
                sections.append(_GB_PM_SQL_GROUNDING[key])
                added_keys.add(key)

    # If no specific section matched, fall back to the full context so
    # genuinely ambiguous questions still get all grounding.
    if not added_keys:
        for v in _GB_PM_SQL_GROUNDING.values():
            sections.append(v)

    return "\n\n".join(s for s in sections if s)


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


def _client_c_dispatch(sql: str, max_rows: int = 500) -> Dict[str, Any]:
    """Route Client C SQL to the right backend:
    - 'rechnung' table → Client C FastAPI SQLite (RECHNUNG CSV with KUNDENNR)
    - Everything else  → MySQL procmine (projects, Mitarbeiter, buchungen, offers)
    """
    if re.search(r'\brechnung\b', sql, re.IGNORECASE):
        return execute_sql_safe_client_c_csv(sql, max_rows=max_rows)
    return execute_sql_safe_mysql(sql, max_rows=max_rows)


def _dispatch_tool(name: str, args: Dict[str, Any], partner: Optional[str] = None) -> Dict[str, Any]:
    if name == "execute_sql_safe":
        sql      = args.get("sql", "")
        max_rows = min(int(args.get("max_rows", 500)), 1000)
        if _is_client_b(partner):
            return execute_sql_safe_firebird(sql, max_rows=max_rows)
        if _is_client_c(partner):
            return _client_c_dispatch(sql, max_rows=max_rows)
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


# ─── Client B canonical query injection ─────────────────────────────────────
# When the SQL writer returns NO_SQL for known Client B question patterns,
# inject the verified canonical query directly, bypassing the LLM entirely.

def _match_client_b_canonical(question: str) -> Optional[str]:
    """Map known Client B question patterns to verified canonical Firebird SQL.
    Returns SQL string if matched, None otherwise.

    ORDER MATTERS: more-specific patterns (stale orders, open invoices) are
    checked BEFORE the general "status transitions" pattern, because both can
    contain the word "Statuswechsel".
    """
    q = question.lower()

    # ── Stale orders (CHECKED FIRST — more specific) ──────────────────────────
    # "seit mehr als 90 Tagen offen und haben keinen Statuswechsel gehabt"
    # Distinguishing feature: a number + "Tage" AND a negation of Statuswechsel.
    stale_m = re.search(r'(\d+)\s*tag', q)
    if stale_m and any(kw in q for kw in [
        "ohne statuswechsel", "keinen statuswechsel", "kein statuswechsel",
        "keine statusänderung", "keine änderung", "keinen wechsel", "unverändert",
        "nicht verändert", "keine veränderung", "nicht geändert",
    ]):
        days = stale_m.group(1)
        return f"""SELECT FIRST 20
  o.ORD_ID,
  MAX(ocl.OCL_TIMESTAMP) AS letzter_wechsel,
  DATEDIFF(DAY, MAX(ocl.OCL_TIMESTAMP), CURRENT_DATE) AS tage_unveraendert
FROM ORDERS o
JOIN ORDERSCHANGELOG ocl ON ocl.OCL_ORD_ID = o.ORD_ID
WHERE o.ORD_ARCHIVINGDATE IS NULL
GROUP BY o.ORD_ID
HAVING DATEDIFF(DAY, MAX(ocl.OCL_TIMESTAMP), CURRENT_DATE) > {days}
ORDER BY tage_unveraendert DESC"""

    # ── Customers with most overdue invoices ──────────────────────────────────
    if any(kw in q for kw in [
        "meisten überfälligen rechnungen", "kunden.*überfällig",
        "überfälligen rechnungen.*kunden", "welche kunden.*rechnung",
        "kunden mit den meisten", "häufigsten mahnung",
    ]) or (
        "überfällig" in q and any(kw in q for kw in ["kunde", "kunden"])
        and any(kw in q for kw in ["rechnung", "rechnungen"])
    ):
        return """SELECT FIRST 15
  TRIM(ada.ADA_NAME1) AS kundenname,
  COUNT(*) AS ueberfaellige_rechnungen,
  CAST(SUM(cin.CIN_OUTSTANDINGAMOUNT) AS NUMERIC(12,2)) AS offener_betrag_eur
FROM CUSTOMERINVOICE cin
JOIN ADDRESSDATA ada ON ada.ADA_ID = cin.CIN_ADA_ID
WHERE cin.CIN_CLOSEDATE IS NULL
  AND cin.CIN_AD_DATE < CURRENT_DATE
  AND cin.CIN_AD_DATE IS NOT NULL
  AND cin.CIN_INVOICEDATE > '2019-01-01'
GROUP BY ada.ADA_NAME1
ORDER BY ueberfaellige_rechnungen DESC"""

    # ── Average AR invoice-to-payment cycle ──────────────────────────────────
    # "Wie lange dauert es durchschnittlich von der Rechnungserstellung bis zur Zahlung?"
    if (
        any(kw in q for kw in ["rechnungserstellung", "rechnungsdatum"])
        and any(kw in q for kw in ["zahlung", "bezahlt", "zahlungsdatum"])
        and any(kw in q for kw in ["durchschnitt", "wie lange", "dauert", "dauer", "durchlaufzeit"])
    ) or any(kw in q for kw in [
        "rechnungserstellung bis zur zahlung", "rechnungserstellung bis zahlung",
        "von der rechnung bis zur zahlung", "von rechnungsdatum bis zahlung",
    ]):
        return """SELECT CAST(AVG(DATEDIFF(DAY, ci.CIN_INVOICEDATE, cp.CPA_DATE)) AS NUMERIC(10,1)) AS avg_tage_bis_zahlung,
  COUNT(*) AS anzahl_rechnungen
FROM CUSTOMERINVOICE ci
JOIN CUSTOMERPAYMENTS cp ON cp.CPA_CIN_ID = ci.CIN_ID
WHERE ci.CIN_INVOICEDATE IS NOT NULL AND cp.CPA_DATE IS NOT NULL
  AND ci.CIN_INVOICEDATE > '2020-01-01'"""

    # ── Open customer invoices outstanding for N days ──────────────────────────
    inv_m = re.search(r'(\d+)\s*tag', q)
    if inv_m and any(kw in q for kw in ["rechnung", "rechnungen"]) and \
            any(kw in q for kw in ["offen", "ausstehend", "unbezahlt"]):
        days = inv_m.group(1)
        wants_total = any(kw in q for kw in [
            "gesamtbetrag", "gesamtsumme", "gesamtmenge", "wie hoch", "wie viel", "betrag",
        ])
        wants_list = any(kw in q for kw in [
            "liste", "listet", "zeige", "zeig", "auflist", "aufzeigen", "zeigen",
        ])
        if wants_list and wants_total:
            # Combined: list of invoices with embedded total from scalar subquery
            return f"""SELECT FIRST 20
  cin.CIN_ID,
  cin.CIN_INVOICEDATE AS rechnungsdatum,
  TRIM(ada.ADA_NAME1) AS kundenname,
  CAST(cin.CIN_OUTSTANDINGAMOUNT AS NUMERIC(14,2)) AS ausstehender_betrag,
  DATEDIFF(DAY, cin.CIN_INVOICEDATE, CURRENT_DATE) AS tage_offen,
  (SELECT COUNT(*) FROM CUSTOMERINVOICE x
   WHERE x.CIN_CLOSEDATE IS NULL AND x.CIN_INVOICEDATE IS NOT NULL
     AND DATEDIFF(DAY, x.CIN_INVOICEDATE, CURRENT_DATE) > {days}) AS gesamt_anzahl,
  (SELECT CAST(SUM(x2.CIN_OUTSTANDINGAMOUNT) AS NUMERIC(14,2)) FROM CUSTOMERINVOICE x2
   WHERE x2.CIN_CLOSEDATE IS NULL AND x2.CIN_INVOICEDATE IS NOT NULL
     AND DATEDIFF(DAY, x2.CIN_INVOICEDATE, CURRENT_DATE) > {days}) AS gesamt_ausstehend
FROM CUSTOMERINVOICE cin
LEFT JOIN ADDRESSDATA ada ON ada.ADA_ID = cin.CIN_ADA_ID
WHERE cin.CIN_CLOSEDATE IS NULL AND cin.CIN_INVOICEDATE IS NOT NULL
  AND DATEDIFF(DAY, cin.CIN_INVOICEDATE, CURRENT_DATE) > {days}
ORDER BY tage_offen DESC"""
        if wants_total:
            # Aggregate only — directly answers "wie hoch ist der Gesamtbetrag?"
            return f"""SELECT COUNT(*) AS anzahl_rechnungen_offen,
  CAST(SUM(CIN_OUTSTANDINGAMOUNT) AS NUMERIC(14,2)) AS gesamtbetrag_ausstehend,
  CAST(SUM(CIN_GROSSPRICE) AS NUMERIC(14,2)) AS gesamtbetrag_brutto
FROM CUSTOMERINVOICE
WHERE CIN_CLOSEDATE IS NULL AND CIN_INVOICEDATE IS NOT NULL
  AND DATEDIFF(DAY, CIN_INVOICEDATE, CURRENT_DATE) > {days}"""
        # List only
        return f"""SELECT FIRST 20
  CIN_ID,
  CIN_INVOICEDATE AS rechnungsdatum,
  CIN_GROSSPRICE AS bruttobetrag,
  CIN_OUTSTANDINGAMOUNT AS ausstehender_betrag,
  DATEDIFF(DAY, CIN_INVOICEDATE, CURRENT_DATE) AS tage_offen
FROM CUSTOMERINVOICE
WHERE CIN_CLOSEDATE IS NULL AND CIN_INVOICEDATE IS NOT NULL
  AND DATEDIFF(DAY, CIN_INVOICEDATE, CURRENT_DATE) > {days}
ORDER BY tage_offen DESC"""

    # ── Supplier invoices missed skonto/discount deadline ─────────────────────
    if any(kw in q for kw in [
        "skontofrist", "skonto", "nicht innerhalb der skonto",
        "skonto verpasst", "skontofähig",
    ]) and any(kw in q for kw in [
        "lieferantenrechnung", "rechnung", "lieferant", "bezahlt",
    ]):
        return """SELECT
  COUNT(*) AS rechnungen_skonto_verpasst
FROM SUPPLIERINVOICE si
WHERE si.SIN_CASHDISCOUNTDATE1 IS NOT NULL
  AND si.SIN_INBOXDATE > '2020-01-01'
  AND NOT EXISTS (
    SELECT 1 FROM SUPPLIERPAYMENTS sp
    WHERE sp.SPA_SIN_ID = si.SIN_ID
      AND sp.SPA_DATE <= si.SIN_CASHDISCOUNTDATE1
  )"""

    # ── AP average payment cycle: supplier receipt → payment ─────────────────
    if any(kw in q for kw in [
        "durchlaufzeit von lieferant", "durchschnittliche durchlaufzeit",
        "lieferanteneingang bis zahlung", "durchschnittliche.*lieferant.*zahlung",
    ]) or (
        "durchlaufzeit" in q and "lieferant" in q
    ) or (
        "durchschnittliche" in q and "lieferanteneingang" in q
    ):
        return """SELECT
  CAST(AVG(DATEDIFF(DAY, si.SIN_INBOXDATE, sp.SPA_DATE)) AS NUMERIC(10,1)) AS avg_tage_bis_zahlung,
  COUNT(*) AS anzahl_rechnungen
FROM SUPPLIERINVOICE si
JOIN SUPPLIERPAYMENTS sp ON sp.SPA_SIN_ID = si.SIN_ID
WHERE si.SIN_INBOXDATE IS NOT NULL AND sp.SPA_DATE IS NOT NULL
  AND si.SIN_INBOXDATE > '2020-01-01'"""

    # ── Late deliveries: POs where actual delivery > promised/requested ───────
    if any(kw in q for kw in [
        "lieferanten.*verzögerung", "verzögerungen zwischen bestelldatum",
        "längsten verzögerungen", "bestelldatum und tatsächlicher lieferung",
    ]) or (
        "lieferant" in q and "verzögerung" in q
    ):
        return """SELECT FIRST 15
  ONS_ID,
  ONS_NR AS bestellnummer,
  ONS_DELIVERYDATEGIV AS versprochenes_datum,
  ONS_DELIVERYDATE AS tatsdaechliches_datum,
  DATEDIFF(DAY, ONS_DELIVERYDATEGIV, ONS_DELIVERYDATE) AS verzoegerung_tage
FROM ORDERINGS
WHERE ONS_DELIVERYDATEGIV IS NOT NULL AND ONS_DELIVERYDATE IS NOT NULL
  AND ONS_DELIVERYDATE > ONS_DELIVERYDATEGIV
ORDER BY verzoegerung_tage DESC"""

    # ── Overdue deliveries: requested vs actual delivery date ─────────────────
    if any(kw in q for kw in [
        "lieferung überfällig", "überfällig", "bestellungen.*überfällig",
        "angefordertes.*lieferdatum", "überfällige lieferung",
    ]) and any(kw in q for kw in ["bestellung", "lieferung", "lieferdatum"]):
        return """SELECT
  COUNT(*) AS ueberfaellige_bestellungen,
  CAST(AVG(DATEDIFF(DAY, ONS_DELIVERYDATEREQ, ONS_DELIVERYDATE)) AS NUMERIC(10,1)) AS avg_verzoegerung_tage
FROM ORDERINGS
WHERE ONS_DELIVERYDATEREQ IS NOT NULL AND ONS_DELIVERYDATE IS NOT NULL
  AND ONS_DELIVERYDATE > ONS_DELIVERYDATEREQ"""

    # ── Employee hours + labour costs this year ───────────────────────────────
    if any(kw in q for kw in [
        "meisten stunden gebucht", "gesamtlohnkosten",
        "stunden.*lohnkosten", "lohnkosten.*stunden",
    ]) or (
        "mitarbeiter" in q and "stunden" in q and
        any(kw in q for kw in ["dieses jahr", "diesem jahr", "in diesem jahr"])
    ):
        return """SELECT FIRST 20
  tem.TEM_EMP_ID AS mitarbeiter_id,
  COUNT(*) AS buchungen,
  CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS gesamtstunden,
  CAST(SUM(tir.TIR_LABOURCOSTS) AS NUMERIC(12,2)) AS gesamtlohnkosten
FROM TIMERECORDS tir
JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
WHERE tir.TIR_VALUE IS NOT NULL
  AND tem.TEM_DATE >= '2026-01-01'
GROUP BY tem.TEM_EMP_ID
ORDER BY gesamtstunden DESC"""

    # ── Monthly hours trend (seasonal pattern) ────────────────────────────────
    if any(kw in q for kw in [
        "monatliche arbeitsstunden", "monatsarbeitsstunden",
        "arbeitsstunden.*über das jahr", "saisonale spitzen",
        "entwickeln.*arbeitsstunden", "entwicklung.*stunden",
    ]) or (
        "monat" in q and "arbeitsstunden" in q
    ) or (
        "saisonal" in q and "stunden" in q
    ):
        return """SELECT
  EXTRACT(YEAR FROM tem.TEM_DATE) AS jahr,
  EXTRACT(MONTH FROM tem.TEM_DATE) AS monat,
  COUNT(*) AS buchungen,
  CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS gesamtstunden
FROM TIMERECORDS tir
JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
WHERE tir.TIR_VALUE IS NOT NULL
  AND tem.TEM_DATE > '2023-01-01'
GROUP BY EXTRACT(YEAR FROM tem.TEM_DATE), EXTRACT(MONTH FROM tem.TEM_DATE)
ORDER BY jahr, monat"""

    # ── CraftNote: activities this month per order ────────────────────────────
    if any(kw in q for kw in [
        "craftsman-aktivitäten", "craftsman aktivitäten",
        "craftsman.*monat", "diesem monat.*erfasst",
        "craftnotelog", "craftnote.*monat",
    ]):
        return """SELECT FIRST 15
  cnl.CNL_ORD_ID AS auftrag_id,
  COUNT(*) AS anzahl_aktivitaeten
FROM CRAFTNOTELOG cnl
WHERE cnl.CNL_TIME >= '2026-05-01' AND cnl.CNL_TIME < '2026-06-01'
  AND cnl.CNL_ORD_ID IS NOT NULL
GROUP BY cnl.CNL_ORD_ID
ORDER BY anzahl_aktivitaeten DESC"""

    # ── Most common activities from ACTIVITIES table (field service) ──────────
    if any(kw in q for kw in [
        "aktivitätsarten.*activities", "aus activities",
        "activities.*außendienst", "häufigsten.*activities",
        "aktivitätsarten.*außendienst", "außendienst.*aktivität",
    ]) or (
        "aktivitätsart" in q and "außendienst" in q
    ):
        return """SELECT FIRST 15
  dgs.DGS_NAME AS aktivitaetsart,
  COUNT(*) AS einsaetze,
  SUM(cnl.CNL_TIMES_OK) AS ok_count,
  SUM(cnl.CNL_TIMES_SKIPPED) AS skip_count
FROM CRAFTNOTELOG cnl
JOIN DOCUMENTS doc ON doc.DOC_ID = cnl.CNL_DOC_ID
JOIN DOCUMENTGROUPS dgs ON dgs.DGS_ID = doc.DOC_DGS_ID
WHERE cnl.CNL_TIME > '2022-01-01'
GROUP BY dgs.DGS_NAME
ORDER BY einsaetze DESC"""

    # ── Delivered but not invoiced ────────────────────────────────────────────
    if any(kw in q for kw in [
        "geliefert aber nicht in rechnung", "geliefert.*nicht.*rechnung",
        "nicht in rechnung gestellt", "geliefert.*unbilled",
    ]):
        return """SELECT COUNT(*) AS geliefert_nicht_berechnet
FROM ORDERS o
WHERE o.ORD_INVOICEDATE IS NULL
  AND o.ORD_CREATIONDATE > '2020-01-01'
  AND EXISTS (
    SELECT 1 FROM DELIVERYNOTEITEMS dni
    WHERE dni.DNI_ORD_ID = o.ORD_ID
  )"""

    # ── Average time: order confirmation → payment ────────────────────────────
    if any(kw in q for kw in [
        "auftragsbestätigung.*zahlungseingang",
        "zahlungseingang.*auftragsbestätigung",
        "durchschnittliche zeit.*auftragsbestätigung",
        "auftragsbestätigung und zahlung",
    ]) or (
        "auftragsbestätigung" in q and "zahlung" in q
        and any(kw in q for kw in ["durchschnitt", "wie lange", "dauer"])
    ):
        return """SELECT
  CAST(AVG(DATEDIFF(DAY, o.ORD_AD_DATE, cp.CPA_DATE)) AS NUMERIC(10,1)) AS avg_tage_bis_zahlung,
  COUNT(*) AS anzahl
FROM ORDERS o
JOIN CUSTOMERINVOICEPOS cip ON cip.CIP_ORD_ID = o.ORD_ID
JOIN CUSTOMERPAYMENTS cp ON cp.CPA_CIN_ID = cip.CIP_CIN_ID
WHERE o.ORD_AD_DATE IS NOT NULL AND cp.CPA_DATE IS NOT NULL
  AND o.ORD_CREATIONDATE > '2020-01-01'"""

    # ── Work effort (hours) per order and per customer ───────────────────────
    if any(kw in q for kw in [
        "arbeitsaufwand.*pro auftrag", "arbeitsaufwand.*auftrag",
        "stunden pro auftrag", "stunden.*auftrag.*kunde",
        "arbeitsstunden.*auftrag", "ressourcenauslastung.*auftrag",
        "projektrentabilität", "projektprofitabilität",
    ]) or (
        any(kw in q for kw in ["arbeitsaufwand", "stunden"])
        and any(kw in q for kw in ["pro auftrag", "je auftrag", "auftrag und kunde"])
    ):
        return """SELECT FIRST 20
  orc.ORC_ORD_ID AS auftrag_id,
  TRIM(ada.ADA_NAME1) AS kundenname,
  COUNT(*) AS buchungen,
  CAST(SUM(tir.TIR_VALUE) AS NUMERIC(10,2)) AS gesamtstunden,
  CAST(SUM(tir.TIR_LABOURCOSTS) AS NUMERIC(12,2)) AS lohnkosten_eur
FROM TIMERECORDS tir
JOIN ORDERCALCULATIONS orc ON orc.ORC_ID = tir.TIR_ORC_ID
JOIN ADDRESSDATA ada ON ada.ADA_ID = orc.ORC_ADA_ID
WHERE tir.TIR_VALUE IS NOT NULL
  AND orc.ORC_ORD_ID IS NOT NULL
GROUP BY orc.ORC_ORD_ID, ada.ADA_NAME1
ORDER BY gesamtstunden DESC"""

    # ── Negative margin / loss-making orders ─────────────────────────────────
    if any(kw in q for kw in [
        "negativen deckungsbeitrag", "verlustaufträge", "verlustprojekte",
        "negativen umsatz", "verlustbringende", "kosten.*umsatz",
        "defizitäre aufträge", "negative marge", "unterdeckung",
        "negative revenue", "negative.*profit",
    ]) or (
        "negativ" in q and any(kw in q for kw in [
            "deckungsbeitrag", "marge", "rentabilität", "gewinn", "umsatz",
        ])
    ):
        return """SELECT FIRST 20
  pra.PRA_NR AS auftragsnummer,
  TRIM(pra.PRA_NAME) AS name,
  CAST(pra.PRA_INVOICESUM AS NUMERIC(12,2)) AS umsatz_netto,
  CAST(pra.PRA_LABOURCOSTS AS NUMERIC(12,2)) AS lohnkosten,
  CAST(pra.PRA_MATERIALCOSTS AS NUMERIC(12,2)) AS materialkosten,
  CAST(pra.PRA_OWNCOSTS AS NUMERIC(12,2)) AS eigenkosten,
  CAST(pra.PRA_INVOICEYIELD AS NUMERIC(12,2)) AS deckungsbeitrag
FROM PROFITANALYSIS pra
WHERE pra.PRA_TYPE = 3
  AND pra.PRA_INVOICEYIELD < 0
  AND pra.PRA_INVOICESUM > 0
  AND pra.PRA_PRR_ID = (SELECT MAX(PRR_ID) FROM PROFITANALYSISRUN)
ORDER BY pra.PRA_INVOICEYIELD ASC"""

    # ── Status transitions (CHECKED LAST — more general) ──────────────────────
    if any(kw in q for kw in [
        "statusübergang", "statusübergänge", "übergänge im auftrags",
        "häufigsten überg", "häufigste überg",
    ]) or (
        "statuswechsel" in q and not any(neg in q for neg in [
            "keinen", "keine", "ohne", "kein",
        ])
    ):
        return """SELECT FIRST 15
  COALESCE(os_old.ORS_NAME, 'Unbekannt') AS von_status,
  COALESCE(os_new.ORS_NAME, 'Unbekannt') AS zu_status,
  COUNT(*) AS anzahl_uebergaenge
FROM ORDERSCHANGELOG ocl
LEFT JOIN ORDERSTATUS os_old ON os_old.ORS_ID = ocl.OCL_ORS_ID_OLD
LEFT JOIN ORDERSTATUS os_new ON os_new.ORS_ID = ocl.OCL_ORS_ID_NEW
WHERE ocl.OCL_ORS_ID_OLD IS NOT NULL AND ocl.OCL_ORS_ID_NEW IS NOT NULL
  AND ocl.OCL_ORS_ID_OLD <> ocl.OCL_ORS_ID_NEW
GROUP BY os_old.ORS_NAME, os_new.ORS_NAME
ORDER BY anzahl_uebergaenge DESC"""

    return None


# ─── System prompts ───────────────────────────────────────────────────────────

_TOOL_SYSTEM_PROMPT = """
You are an expert assistant for Business Intelligence (BI) and Process Mining.
You are connected to a database described in the context below.

TOOL CONSTRAINT — CRITICAL:
The ONE AND ONLY tool available to you is `execute_sql_safe`.
Do NOT call any other tool name under any circumstance.
Invalid names (NEVER use): `container.exec`, `docker`, `bash`, `shell`, `run`,
`exec`, `isql`, `firebird`, `sql_exec`, or anything else.
If you want to query the database, the tool name MUST be exactly: execute_sql_safe

DECISION ORDER (apply in this exact order):

STEP 1 — Is the question asking for ANY data value (number, list, name,
count, total, ranking, row, join, time range)? Examples that MUST go through
execute_sql_safe:
  • "How many projects do we have?"                    → SELECT COUNT(*) FROM …
  • "Top 10 customers by invoiced amount"              → SELECT … ORDER BY … LIMIT 10
  • "Total revenue in 2024"                            → SELECT SUM(…) WHERE year=2024
  • "List active suppliers"                            → SELECT … FROM suppliers …
  • "Show last 5 invoices"                             → SELECT … ORDER BY date DESC LIMIT 5
  • "How many rows in t_akte?"                         → SELECT COUNT(*) FROM t_akte
  • "Was sind die häufigsten Statusübergänge?"         → SQL on ORDERSCHANGELOG + ORDERSTATUS
  • "Welche Aufträge sind seit 90 Tagen ohne Wechsel?" → SQL on ORDERS + ORDERSCHANGELOG
  • "Welche Rechnungen sind seit 60 Tagen offen?"      → SQL on CUSTOMERINVOICE
  • Any question with "Statusübergänge", "Statuswechsel", "offen seit X Tagen",
    "Auftragsworkflow", "häufigsten", "wie lange dauern" → ALWAYS SQL (STEP 1)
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
  • "Statusübergänge / Statuswechsel" questions — the snapshot has NO transition
    frequency or duration data; these always require querying ORDERSCHANGELOG
  • "Aufträge offen seit X Tagen ohne Statuswechsel" — always SQL via ORDERS + ORDERSCHANGELOG
  • "Rechnungen offen seit X Tagen" — always SQL via CUSTOMERINVOICE
  The snapshot has NO case IDs, NO individual rows, NO row-level data.
  Never try to answer a "list of cases" or "status transitions" question from the snapshot.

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
You are a database expert. Your job: write a SQL SELECT query for the question.

DEFAULT RULE: Write SQL. ANY question about business data needs SQL.
  A query that might be wrong is ALWAYS better than NO_SQL for a real question.

Output format — exactly one of:
  ```sql
  SELECT ...
  ```
  or the literal token: NO_SQL

NO_SQL is ONLY valid for these two cases:
  1. Pure greeting with no question: "hi", "hallo", "danke", "thanks", "bye"
  2. Asking to DEFINE or EXPLAIN a concept, with no data needed:
     "Was ist ein Heuristics Miner?", "Erkläre was ORDERS enthält"

EVERYTHING ELSE requires SQL — especially:
  • Any German question asking about: Aufträge, Rechnungen, Kunden, Lieferanten,
    Mitarbeiter, Statusübergänge, Statuswechsel, Auftragsworkflow, Wartezeiten,
    offen seit X Tagen, keinen Statuswechsel, häufigsten, wie lange dauern,
    ungewöhnlich lang, langlaufende, durchschnittliche Dauer
  • ANY question with a count, sum, average, list, ranking, or comparison

When context contains CANONICAL QUERY examples — use those exact patterns.
Do NOT add prose. Output ONLY the SQL block or NO_SQL.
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
    frontend doesn't send partner_type explicitly. `pm_client_b_*` → client_b,
    `legacy_client_c` → client_c, anything else with a `pm_` prefix → Client A."""
    if not perspective_id:
        return None
    if perspective_id.startswith("pm_client_b_"):
        return "client_b"
    if perspective_id == "legacy_client_c":
        return "client_c"
    if perspective_id.startswith("pm_"):
        return "client_a"
    return None


def _load_sql_context(partner: Optional[str] = None) -> str:
    """Compact schema from introspect.json for SQL generation. ``partner``
    scopes the lookup so a Client A session never sees Client B's Firebird schema
    (or vice versa). When omitted, falls back to the most recent introspect
    across all partners."""
    if _is_client_c(partner):
        return _CLIENT_C_SQL_CONTEXT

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


def _sanitize_tool_sql(raw: str) -> str:
    """Clean SQL coming from a model tool-call argument or two-stage extraction.

    Handles: code fences, explanatory prose before SELECT, leading SQL block
    comments (/* ... */) and line comments (-- ...) that the model sometimes
    prepends, causing the safety regex to fail.
    """
    if not raw:
        return raw
    # 1. Strip code fences if present
    m = re.search(r"```sql\s*(.*?)\s*```", raw, re.DOTALL | re.IGNORECASE)
    if m:
        raw = m.group(1).strip()
    else:
        # 2. Trim any leading non-SQL prose by finding the first SELECT/WITH
        m2 = re.search(r"\b(SELECT|WITH)\b", raw, re.IGNORECASE)
        if m2:
            raw = raw[m2.start():].strip()
    # 3. Strip leading SQL block comments (/* ... */) or line comments (-- ...)
    #    that the model sometimes adds before the SELECT keyword.
    stripped = re.sub(
        r"^\s*(?:/\*.*?\*/|--[^\n]*\n?)\s*", "", raw.strip(), flags=re.DOTALL
    ).strip()
    return stripped if stripped else raw.strip()


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    matches = re.findall(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if not matches:
        return None
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return None


def _strip_json_block(text: str) -> str:
    # Strip complete JSON block at the end
    cleaned = re.sub(r"\s*```json\s*.*?\s*```\s*$", "", text, flags=re.DOTALL).strip()
    if cleaned != text.strip():
        return cleaned
    # Also strip incomplete JSON block — model was truncated before closing ```
    cleaned = re.sub(r"\s*```json\s*.*$", "", text, flags=re.DOTALL).strip()
    return cleaned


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
    model = req.ollama_model or _DEFAULT_CHAT_MODEL
    lang  = _normalize_lang(req.language)
    logger.info("─── /chat/v2 | provider={} | model={} | lang={} | q={!r}", LLM_PROVIDER, model, lang, req.question[:120])

    async def token_stream():
        client    = get_chat_client()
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

        # Inject Heuristics Miner algorithm reference for Client A, Client B, or
        # whenever a specific pm_ perspective is active.
        pm_algo_ctx = (
            _PM_ALGORITHM_KNOWLEDGE
            if _is_ks_partner(active_partner)
            or _is_client_b(active_partner)
            or _is_client_c(active_partner)
            or (req.perspective_id and _pm_handcrafted.is_handcrafted(req.perspective_id))
            else ""
        )

        # Always inject the full partner-specific context (BI domain map + all PM
        # perspective groundings) so any question works regardless of which
        # perspective the user has selected.
        if _is_client_b(active_partner):
            partner_context = _client_b_full_context()
            pm_sql_ground = ""
            ks_context = ""
        elif _is_client_c(active_partner):
            partner_context = _client_c_full_context()
            pm_sql_ground = ""
            ks_context = ""
        elif _is_ks_partner(active_partner):
            partner_context = _ks_full_context()
            pm_sql_ground = ""
            ks_context = ""
        else:
            partner_context = ""
            ks_context = ""
            pm_sql_ground = _pm_case_sql_grounding(req.perspective_id)

        parts = [p for p in [sql_context, bi_context, pm_algo_ctx, pm_sql_ground, partner_context] if p]
        prompt_context = "\n\n".join(parts)

        # Inject Firebird SQL-syntax rules when Client B is the active partner
        # so the LLM writes Firebird-compatible queries instead of PostgreSQL ones.
        fb_note = _firebird_sql_note() if _is_client_b(active_partner) else ""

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
                any_valid_tool = False
                for tc in tool_calls:
                    fn_name = tc.function.name
                    fn_args = tc.function.arguments

                    # Guard: only execute_sql_safe is a valid tool name.
                    # Models occasionally hallucinate names like 'container.exec'.
                    if fn_name != "execute_sql_safe":
                        logger.warning(
                            "Unknown tool name '{}' — skipping (only execute_sql_safe is valid)",
                            fn_name,
                        )
                        tool_messages.append({
                            "role": "tool",
                            "content": json.dumps({
                                "error": (
                                    f"Tool '{fn_name}' does not exist. "
                                    "The only available tool is execute_sql_safe."
                                )
                            }),
                        })
                        continue

                    any_valid_tool = True
                    raw_sql = fn_args.get("sql", "")
                    sql     = _sanitize_tool_sql(raw_sql)
                    if sql != raw_sql:
                        logger.info("Tool SQL sanitized | before={!r:.120} | after={!r:.120}", raw_sql, sql)
                        fn_args = {**fn_args, "sql": sql}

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

                if not any_valid_tool:
                    # All tool calls were to unknown/hallucinated tool names.
                    # Fall through to the two-stage pipeline instead of letting
                    # the model generate a confused greeting.
                    logger.warning(
                        "No valid execute_sql_safe calls — falling back to two-stage pipeline"
                    )
                    used_tool_calling = False
                else:
                    # Stream final formatted answer
                    try:
                        async for chunk in await client.chat(
                            model=model,
                            messages=tool_messages,
                            stream=True,
                            options=_FORMAT_OLLAMA_OPTIONS,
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

            # Stage 1: SQL generation
            # For Client B: check canonical patterns FIRST (verified, correct SQL).
            # This bypasses the SQL writer entirely for known question patterns,
            # avoiding bad exploratory queries like information_schema lookups.
            sql: Optional[str] = None
            if _is_client_b(active_partner):
                sql = _match_client_b_canonical(req.question)
                if sql:
                    logger.info("Client B canonical query used directly: {}", sql[:100])

            if sql is None:
                try:
                    # SQL writer sees the schema PLUS a focused grounding block.
                    # For Client B: use _select_client_b_grounding() to send only
                    # the relevant perspective sections (~7-10k chars) instead of the
                    # full 34k context — this keeps the SQL writer under the 16k token
                    # limit and prevents context-bloat-induced NO_SQL responses.
                    if _is_client_b(active_partner):
                        sql_grounding = _select_client_b_grounding(req.question)
                        logger.debug(
                            "Client B SQL grounding: {} chars",
                            len(sql_grounding),
                        )
                    else:
                        sql_grounding = partner_context or pm_sql_ground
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
                # Strip leading SQL comments that the model sometimes prepends —
                # the safety check requires the query to start with SELECT/WITH.
                if sql:
                    sql = _sanitize_tool_sql(sql)
                logger.info("Two-stage SQL: {}", (sql or "NO_SQL")[:200])

                # Last-resort: if SQL writer returned NO_SQL for a known Client B
                # operational question, inject the canonical query.
                if sql is None and _is_client_b(active_partner):
                    sql = _match_client_b_canonical(req.question)
                    if sql:
                        logger.info("Client B canonical query injected (NO_SQL fallback): {}", sql[:100])

            sql_error: Optional[str] = None
            if _is_client_b(active_partner):
                _sql_exec = execute_sql_safe_firebird
            elif _is_client_c(active_partner):
                _sql_exec = _client_c_dispatch
            else:
                _sql_exec = execute_sql_safe

            if sql:
                yield f"data: {json.dumps({'type': 'sql', 'sql': sql})}\n\n"
                result = await asyncio.to_thread(_sql_exec, sql)
                if "error" in result:
                    sql_error = result["error"]
                    logger.warning("Two-stage SQL error: {}", sql_error)
                    # If the safety check blocked a model-generated query, try
                    # the canonical pattern as a last-resort fallback.
                    if "Only SELECT" in sql_error and _is_client_b(active_partner):
                        fallback = _match_client_b_canonical(req.question)
                        if fallback:
                            logger.info("Canonical fallback after safety-check error")
                            sql = fallback
                            result = await asyncio.to_thread(_sql_exec, sql)
                            if "error" not in result:
                                sql_error = None
                                query_result = result
                                logger.info("Canonical fallback → {} rows", result.get("row_count", 0))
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
                    options=_FORMAT_OLLAMA_OPTIONS,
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
