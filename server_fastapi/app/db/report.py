"""Generate a markdown database report from preprocessing artifacts.

Usage:
    python -m app.db.report <run_id>
    python -m app.db.report <run_id> --top 20 --out report.md
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import artifacts as art

# ---------------------------------------------------------------------------
# Table-selection scoring
# ---------------------------------------------------------------------------

# Entity types that are pure reference/lookup data — penalised in scoring.
_LOOKUP_ENTITIES = {
    "bank_lookup", "postal_code", "exchange_rate", "unknown_lookup",
}

# Table name substrings that signal a geo/postal reference table.
_LOOKUP_NAME_HINTS = (
    "plz", "blz", "strasse", "postfach", "plzstrasse",
)


def _is_lookup_table(table_name: str, entity: str, row_count: int, col_count: int) -> bool:
    """Return True if this table is likely a pure reference/lookup table."""
    name = table_name.split(".")[-1].lower()
    # Few columns + many rows = lookup dictionary (e.g. postal codes, bank codes)
    if col_count <= 7 and row_count > 5_000:
        return True
    # Name-based hints
    if any(hint in name for hint in _LOOKUP_NAME_HINTS):
        return True
    if entity in _LOOKUP_ENTITIES:
        return True
    return False


def _score_table(
    table: Dict,
    desc: Dict,
    edge_count: int,
    perspective_tables: set,
    recipe_tables: set,
) -> float:
    """Score a table 0–100 for report importance.

    Criteria:
      - Row count (log-scaled)         0–30 pts
      - Relationship edges             0–25 pts
      - Named business entity          0–15 pts
      - Appears in a PM perspective    +10 pts
      - Appears as an event-log recipe +10 pts
      - Lookup table penalty           -40 pts
    """
    row_count = table.get("row_count", 0)
    col_count = len(table.get("columns", []))
    tname = f"{table['schema']}.{table['table']}"
    entity = desc.get("business_entity", "") or ""

    import math
    # Row score: log10 scale, max at ~1M rows
    row_score = min(30.0, max(0.0, math.log10(row_count + 1) * 5))

    # Edge score: max at ~300 edges
    edge_score = min(25.0, edge_count * 0.08)

    # Entity score: known entities get full points, "unknown" gets 0
    entity_score = 0.0 if entity in ("", "unknown") else 15.0

    # Perspective / recipe bonus
    perspective_bonus = 10.0 if tname in perspective_tables else 0.0
    recipe_bonus = 10.0 if tname in recipe_tables else 0.0

    # Lookup penalty
    lookup_penalty = -40.0 if _is_lookup_table(tname, entity, row_count, col_count) else 0.0

    return row_score + edge_score + entity_score + perspective_bonus + recipe_bonus + lookup_penalty


def select_top_tables(
    tables: List[Dict],
    descriptions: List[Dict],
    relationships: Dict,
    perspectives: List[Dict],
    recipes: List[Dict],
    top_n: int = 16,
) -> List[Dict]:
    """Return the top_n most important tables, ranked by score."""
    desc_map = {d.get("_table"): d for d in descriptions}

    edge_count: Dict[str, int] = defaultdict(int)
    for e in relationships.get("edges", []):
        edge_count[e["from_table"]] += 1
        edge_count[e["to_table"]] += 1

    perspective_tables: set = set()
    for p in perspectives:
        for at in p.get("activity_tables", []):
            perspective_tables.add(at["table"])
        if p.get("anchor_table"):
            perspective_tables.add(p["anchor_table"])

    recipe_tables = {r["table"] for r in recipes if r.get("table")}

    scored = []
    for t in tables:
        tname = f"{t['schema']}.{t['table']}"
        d = desc_map.get(tname, {})
        score = _score_table(
            t, d, edge_count[tname], perspective_tables, recipe_tables
        )
        scored.append((score, t, d))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [(t, d, score) for score, t, d in scored[:top_n]]


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------

_GERMAN_GLOSSARY = {
    "kundennr": "customer number",
    "objektnr": "project/object number",
    "lfdnr": "running/sequence number",
    "datei": "file/case number",
    "betrag": "amount",
    "datum": "date",
    "mitarbeiter": "employee",
    "modiat": "modification date",
    "liefernr": "supplier/delivery number",
    "auftragnr": "order number",
    "artikelnr": "article number",
    "artikelnummer": "article number",
    "dokumentnr": "document number",
    "anschrift": "address",
    "rnummer": "reference/invoice number",
    "bestellnr": "order number",
    "auszugnr": "bank statement reference",
    "konto": "account",
    "waehrung": "currency",
    "mwst": "VAT",
    "skonto": "cash discount",
    "rabatt": "discount",
    "bruttopreise": "gross price",
    "nettosumme": "net sum",
    "zahlart": "payment method",
    "kostenart": "cost type",
    "kurs": "exchange rate",
    "fibuuebertragen": "transferred to financial accounting",
    "gebucht": "booked/posted",
    "offen": "open/outstanding",
    "mandant": "client/tenant",
    "benutzer": "user",
    "station": "workstation",
    "art": "type/category",
    "typ": "type",
    "menge": "quantity",
    "einheit": "unit",
    "epreis": "unit price",
    "gpreis": "total price",
    "preispro": "price per unit",
    "proddatum": "production date",
    "liefdatum": "delivery date",
    "preisdatum": "price date",
    "baustart": "construction start",
    "bauende": "construction end",
    "lieferwunsch": "requested delivery date",
    "kreditlim": "credit limit",
    "ebetrag": "entry amount",
}


def _format_key_columns(key_cols: List[Dict]) -> str:
    if not key_cols:
        return "_none detected_"
    parts = []
    for c in key_cols[:8]:
        name = c.get("name", "")
        meaning = c.get("meaning", "")
        parts.append(f"`{name}`" + (f" — {meaning}" if meaning else ""))
    return "\n".join(f"- {p}" for p in parts)


def _format_notes(notes: List[str]) -> str:
    if not notes:
        return ""
    return "\n".join(f"> {n}" for n in notes[:2])


def _bi_examples(entity: str, table_name: str) -> List[str]:
    """Return generic BI question examples based on entity type."""
    name = table_name.split(".")[-1]
    examples_by_entity = {
        "customer": [
            "How many active customers do we have?",
            "Which customers have the highest revenue this year?",
            "Show customers with outstanding invoices.",
        ],
        "invoice": [
            "What is the total invoiced amount this month?",
            "Show all unpaid invoices.",
            "Which customer has the highest open balance?",
        ],
        "invoice_line_item": [
            "What are the most billed items this quarter?",
            "Show line items for invoice X.",
        ],
        "invoice_line": [
            "Show all line items for supplier invoice Y.",
            "What is the VAT breakdown across invoice lines?",
        ],
        "document_line_item": [
            "What article types appear most in documents?",
            "Show line items for document X.",
            "Total quantity ordered per article this year.",
        ],
        "work_record": [
            "How many work hours were logged per project?",
            "Which employee logged the most hours this month?",
            "What is the labor cost per customer?",
        ],
        "product": [
            "Show articles below minimum stock.",
            "What is the price list for supplier X?",
            "Which articles have the highest margin?",
        ],
        "cash_book_entry": [
            "What is the daily cash balance?",
            "Show all cash receipts this month.",
            "Which cash transactions have not been reconciled?",
        ],
        "offer": [
            "What is the cost breakdown for project X?",
            "Show all open offers.",
            "Where do margins differ most between offer and invoice?",
        ],
        "status_history": [
            "How many users are active daily?",
            "Which workstations are used most?",
            "Show activity log for user X.",
        ],
        "project": [
            "Show all active projects.",
            "Which projects are overdue?",
            "What is the planned vs. actual effort per project?",
        ],
    }
    return examples_by_entity.get(entity, [
        f"Show all records in {name}.",
        f"How many entries does {name} have this month?",
    ])


def generate_report(
    run_id: str,
    top_n: int = 16,
    db_name: Optional[str] = None,
    connection_info: Optional[str] = None,
) -> str:
    """Load artifacts for run_id and return the full markdown report string."""
    tables = art.load_artifact(run_id, "introspect.json")
    descriptions = art.load_artifact(run_id, "descriptions.json")
    relationships = art.load_artifact(run_id, "relationships.json")
    perspectives = art.load_artifact(run_id, "perspectives.json")
    recipes = art.load_artifact(run_id, "recipes.json")
    bi_meta = art.load_artifact(run_id, "bi_metadata.json")

    top_tables = select_top_tables(
        tables, descriptions, relationships, perspectives, recipes, top_n=top_n
    )

    total_tables = len(tables)
    total_rows = sum(t.get("row_count", 0) for t in tables)
    node_count = len(relationships.get("nodes", []))
    edge_count = len(relationships.get("edges", []))
    measure_count = len(bi_meta.get("measures", []))
    dimension_count = len(bi_meta.get("dimensions", []))
    date_col_count = len(bi_meta.get("date_columns", []))
    perspective_count = len(perspectives)
    recipe_count = len(recipes)

    lines: List[str] = []

    # ── Header ──────────────────────────────────────────────────────────────
    title = db_name or "Database"
    lines += [
        f"# Database Report: {title}",
        "",
        f"**Generated:** {date.today().isoformat()}  ",
        f"**Run ID:** `{run_id}`  ",
    ]
    if connection_info:
        lines += [f"**Connection:** {connection_info}  "]
    lines += [
        f"**Non-empty tables:** {total_tables}  ",
        f"**Total rows:** {total_rows:,}",
        "",
        "---",
        "",
    ]

    # ── Executive summary ────────────────────────────────────────────────────
    lines += [
        "## Summary Statistics",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Non-empty tables | {total_tables} |",
        f"| Total rows | {total_rows:,} |",
        f"| Relationship edges | {edge_count:,} (across {node_count} nodes) |",
        f"| BI measures | {measure_count} |",
        f"| BI dimensions | {dimension_count} |",
        f"| Date columns | {date_col_count} |",
        f"| Process perspectives | {perspective_count} |",
        f"| Event-log recipes | {recipe_count} |",
        "",
        "---",
        "",
    ]

    # ── Table selection rationale ────────────────────────────────────────────
    lines += [
        "## Table Selection",
        "",
        f"The following {top_n} tables were selected as the most important based on a "
        "composite score of: **row count** (log-scaled), **relationship connectivity** "
        "(number of inferred edges), **business entity classification** (from LLM descriptions), "
        "and **presence in process perspectives or event-log recipes**. "
        "Pure reference/lookup tables (postal codes, bank codes, etc.) are automatically "
        "penalised regardless of row count.",
        "",
    ]

    # Score table
    lines += ["| # | Table | Rows | Edges | Entity | Score |", "|---|-------|------|-------|--------|-------|"]
    edge_count_map: Dict[str, int] = defaultdict(int)
    for e in relationships.get("edges", []):
        edge_count_map[e["from_table"]] += 1
        edge_count_map[e["to_table"]] += 1

    for i, (t, d, score) in enumerate(top_tables, 1):
        tname = f"{t['schema']}.{t['table']}"
        entity = d.get("business_entity", "") or "—"
        ec = edge_count_map[tname]
        lines.append(
            f"| {i} | `{tname}` | {t['row_count']:,} | {ec} | {entity} | {score:.0f} |"
        )

    lines += ["", "---", ""]

    # ── Per-table sections ───────────────────────────────────────────────────
    lines += ["## Key Tables", ""]

    for i, (t, d, score) in enumerate(top_tables, 1):
        tname = f"{t['schema']}.{t['table']}"
        short_name = t["table"]
        row_count = t["row_count"]
        col_count = len(t.get("columns", []))
        entity = d.get("business_entity", "") or "unknown"
        purpose = d.get("table_purpose", "_No description available._")
        key_cols = d.get("key_columns", [])
        notes = d.get("notes", [])
        bi_examples = _bi_examples(entity, tname)

        lines += [
            f"### {i}. `{short_name}` — {row_count:,} rows",
            "",
            f"**Entity type:** `{entity}` &nbsp;|&nbsp; **Columns:** {col_count} &nbsp;|&nbsp; **Relationship edges:** {edge_count_map[tname]}",
            "",
            f"**What it is:** {purpose}",
            "",
        ]

        if key_cols:
            lines += ["**Key columns:**", ""]
            lines += [_format_key_columns(key_cols), ""]

        if notes:
            lines += ["**Notes:**", ""]
            lines += [_format_notes(notes), ""]

        if bi_examples:
            lines += [
                "**Example BI questions:**",
                "",
            ] + [f'- "{q}"' for q in bi_examples] + [""]

        lines += ["---", ""]

    # ── Process perspectives ─────────────────────────────────────────────────
    lines += [
        "## Process Mining Perspectives",
        "",
        "| Perspective | Case ID | Anchor Table | Tables |",
        "|-------------|---------|--------------|--------|",
    ]
    for p in sorted(perspectives, key=lambda x: x.get("activity_table_count", 0), reverse=True):
        label = p.get("label", p.get("perspective_id", ""))
        case_id = p.get("case_id_column", "")
        anchor = p.get("anchor_table") or "—"
        n_tables = p.get("activity_table_count", 0)
        lines.append(f"| {label} | `{case_id}` | `{anchor}` | {n_tables} |")

    lines += [
        "",
        "---",
        "",
    ]

    # ── BI Chatbot query guide ────────────────────────────────────────────────
    lines += [
        "## BI Chatbot Query Guide",
        "",
        "### Sales & Revenue",
        "- \"What is the total revenue per customer this year?\"",
        "- \"Show me the top 10 customers by invoice value.\"",
        "- \"How many documents were created per month?\"",
        "",
        "### Finance & Payments",
        "- \"Which invoices are still unpaid?\"",
        "- \"What is the total open receivables?\"",
        "- \"Show all supplier invoices due this week.\"",
        "",
        "### Operations",
        "- \"How many work hours were logged per project?\"",
        "- \"Show planned jobs per employee for next week.\"",
        "- \"What materials were ordered for project X?\"",
        "",
        "### Inventory",
        "- \"What is the current stock level for article X?\"",
        "- \"Show articles below minimum stock.\"",
        "- \"What were the last 10 deliveries from supplier Y?\"",
        "",
        "### Audit & Process",
        "- \"How long does it take from document creation to invoice?\"",
        "- \"Which employees processed the most documents?\"",
        "- \"Show the document activity log for customer X.\"",
        "",
        "---",
        "",
    ]

    # ── German glossary ───────────────────────────────────────────────────────
    lines += [
        "## Column Name Glossary (German → English)",
        "",
        "| Column | Meaning |",
        "|--------|---------|",
    ]
    for col, meaning in sorted(_GERMAN_GLOSSARY.items()):
        lines.append(f"| `{col}` | {meaning} |")

    lines += [""]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a markdown DB report from preprocessing artifacts.")
    parser.add_argument("run_id", help="Run ID (e.g. 20260313T083621Z)")
    parser.add_argument("--top", type=int, default=16, help="Number of top tables to include (default: 16)")
    parser.add_argument("--db-name", default=None, help="Database name for the report title")
    parser.add_argument("--connection", default=None, help="Connection info string for the report header")
    parser.add_argument("--out", default=None, help="Output file path (default: artifacts/<run_id>/report.md)")
    args = parser.parse_args()

    report = generate_report(
        run_id=args.run_id,
        top_n=args.top,
        db_name=args.db_name,
        connection_info=args.connection,
    )

    if args.out:
        out_path = Path(args.out)
    else:
        out_path = Path("artifacts") / args.run_id / "report.md"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"Report written to: {out_path}")


if __name__ == "__main__":
    main()
