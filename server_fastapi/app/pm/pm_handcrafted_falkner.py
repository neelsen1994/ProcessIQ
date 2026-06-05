"""
Hand-crafted process event log builders for Falkner (MySQL / procmine).

Sibling module to ``pm_handcrafted`` (Reiter & Vogt Bau / Postgres) and
``pm_handcrafted_Ahrenfeld`` (Firebird).

Each public builder returns a DataFrame with columns:
  project_id  (str)  — case identifier (may be invoice_id, project_id, etc.)
  activity    (str)  — activity label
  timestamp   (str)  — "YYYY-MM-DD HH:MM:SS+0000"

Database: MySQL container ``mysql_server``, database ``procmine``.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)

# ── MySQL connection ──────────────────────────────────────────────────────────

def _get_conn():
    import mysql.connector
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "mysql_server"),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", "YourPassword"),
        database=os.getenv("MYSQL_DATABASE", "procmine"),
        connection_timeout=30,
    )


# ── Shared helpers ────────────────────────────────────────────────────────────

_SENTINEL_DATES = {"1111-11-11", "0000-00-00", "1899-12-30", "1900-01-01"}


def _clean(ts: Any) -> Optional[pd.Timestamp]:
    if ts is None:
        return None
    s = str(ts).strip()
    if not s or s in _SENTINEL_DATES or s.startswith("1111"):
        return None
    try:
        t = pd.Timestamp(s)
    except Exception:
        return None
    if t.year < 2000 or t.year > 2040:
        return None
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _fmt(t: Optional[pd.Timestamp]) -> Optional[str]:
    return t.strftime("%Y-%m-%d %H:%M:%S") + "+0000" if t else None


def _qry(conn, sql: str) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _ev(cid: str, label: str, ts_raw: Any) -> Optional[Dict[str, str]]:
    ts = _clean(ts_raw)
    if ts is None:
        return None
    return {"project_id": cid, "activity": label, "timestamp": _fmt(ts)}


# ── Builder 1 — Invoice / Payment Lifecycle ───────────────────────────────────
# Case ID: invoice_id
# Reveals the billing pattern variants: simple Rechnung vs. instalment chains.
# 502 invoices, avg payment time 16.5 days, outliers to 358 days.

_INVOICE_TYP_LABEL = {
    "Schlussrechnung":      "Schlussrechnung gestellt",
    "Gutschrift":           "Gutschrift erstellt",
    "Teilrechnung":         "Teilrechnung gestellt",
    "Intervallvorlage":     "Intervallvorlage erstellt",
}


def _invoice_activity_label(typ: str) -> str:
    if not typ:
        return "Rechnung erstellt"
    if typ in _INVOICE_TYP_LABEL:
        return _INVOICE_TYP_LABEL[typ]
    # Abschlags-, A-Konto-, 1./2. Abschlags- all map to the same label
    if "abschlags" in typ.lower() or "a-konto" in typ.lower():
        return "Abschlagsrechnung gestellt"
    return "Rechnung erstellt"


def _build_finance(conn) -> pd.DataFrame:
    invoices = _qry(conn, """
        SELECT invoice_id, project_id, invoice_date, typ, amount, paid_amount
        FROM modul_invoice_important
        WHERE invoice_date IS NOT NULL
          AND invoice_date NOT LIKE '%1111%'
          AND invoice_date > '2019-01-01'
    """)

    payments = _qry(conn, """
        SELECT invoice_id, paid_date, paid_amount
        FROM modul_invoice_paid_important
        WHERE paid_date IS NOT NULL
          AND paid_date NOT LIKE '%1111%'
          AND paid_date > '2019-01-01'
    """)

    pay_by_inv: Dict[str, List] = {}
    for p in payments:
        iid = str(p["invoice_id"])
        pay_by_inv.setdefault(iid, []).append(p)

    events: List[Dict] = []
    for inv in invoices:
        cid = str(inv["invoice_id"])
        label = _invoice_activity_label(str(inv.get("typ") or ""))
        e = _ev(cid, label, inv.get("invoice_date"))
        if e:
            events.append(e)

        for pay in pay_by_inv.get(cid, []):
            e2 = _ev(cid, "Zahlung eingegangen", pay.get("paid_date"))
            if e2:
                events.append(e2)

        # Mark unpaid invoices explicitly so they appear as dead-end paths
        if not pay_by_inv.get(cid):
            base = _clean(inv.get("invoice_date"))
            if base:
                events.append({
                    "project_id": cid,
                    "activity":   "Rechnung offen",
                    "timestamp":  _fmt(base + pd.Timedelta(days=1)),
                })

    return pd.DataFrame(events)


# ── Builder 2 — Project Lifecycle ─────────────────────────────────────────────
# Case ID: project_id
# Improves the flat legacy graph: typed invoice activities, first/last work day,
# and a "Angebot nicht abgerechnet" sentinel for 243 stalled projects.

def _build_project_lifecycle(conn) -> pd.DataFrame:
    projects = _qry(conn, """
        SELECT project_id, project_date, project_name1
        FROM modul_project_important
        WHERE project_date IS NOT NULL AND project_date > '2019-01-01'
    """)

    offers = _qry(conn, """
        SELECT project_id, MIN(offer_date) AS first_offer
        FROM modul_offer_important
        WHERE offer_date IS NOT NULL AND offer_date NOT LIKE '%1111%'
          AND offer_date > '2019-01-01'
        GROUP BY project_id
    """)

    # First and last labor booking per project (avoids flooding graph with 15k rows)
    bookings = _qry(conn, """
        SELECT projectid,
               MIN(datum) AS first_booking,
               MAX(datum) AS last_booking
        FROM modul_kostenkontrolle_buchungen_important
        WHERE datum IS NOT NULL AND datum > '2019-01-01'
        GROUP BY projectid
    """)

    invoices = _qry(conn, """
        SELECT project_id, invoice_date, typ
        FROM modul_invoice_important
        WHERE invoice_date IS NOT NULL AND invoice_date NOT LIKE '%1111%'
          AND invoice_date > '2019-01-01'
        ORDER BY project_id, STR_TO_DATE(invoice_date, '%Y-%m-%d')
    """)

    payments = _qry(conn, """
        SELECT i.project_id, MIN(p.paid_date) AS first_payment
        FROM modul_invoice_important i
        JOIN modul_invoice_paid_important p ON p.invoice_id = i.invoice_id
        WHERE p.paid_date IS NOT NULL AND p.paid_date NOT LIKE '%1111%'
          AND p.paid_date > '2019-01-01'
        GROUP BY i.project_id
    """)

    offer_map = {str(r["project_id"]): r["first_offer"] for r in offers}
    booking_map = {str(r["projectid"]): r for r in bookings}
    payment_map = {str(r["project_id"]): r["first_payment"] for r in payments}

    # Which projects have at least one invoice?
    invoiced_projects: set = {str(r["project_id"]) for r in invoices}

    # First instalment and final invoice per project
    first_instalment: Dict[str, str] = {}
    first_final: Dict[str, str] = {}
    for r in invoices:
        pid = str(r["project_id"])
        typ = str(r.get("typ") or "")
        lbl = _invoice_activity_label(typ)
        if lbl == "Abschlagsrechnung gestellt" and pid not in first_instalment:
            first_instalment[pid] = r["invoice_date"]
        elif lbl in ("Schlussrechnung gestellt", "Rechnung erstellt") and pid not in first_final:
            first_final[pid] = r["invoice_date"]

    events: List[Dict] = []
    for proj in projects:
        cid = str(proj["project_id"])

        # 1. Project created
        e = _ev(cid, "Projekt angelegt", proj.get("project_date"))
        if e:
            events.append(e)

        # 2. Offer created
        if cid in offer_map:
            e = _ev(cid, "Angebot erstellt", offer_map[cid])
            if e:
                events.append(e)

        # 3. Work started / ended
        bk = booking_map.get(cid)
        if bk:
            e = _ev(cid, "Arbeit begonnen", bk.get("first_booking"))
            if e:
                events.append(e)
            # Only add "Arbeit abgeschlossen" if last != first (project had multiple days)
            if bk.get("last_booking") != bk.get("first_booking"):
                e = _ev(cid, "Arbeit abgeschlossen", bk.get("last_booking"))
                if e:
                    events.append(e)

        # 4. Invoice events
        if cid in first_instalment:
            e = _ev(cid, "Abschlagsrechnung gestellt", first_instalment[cid])
            if e:
                events.append(e)
        if cid in first_final:
            e = _ev(cid, "Rechnung gestellt", first_final[cid])
            if e:
                events.append(e)

        # 5. Payment
        if cid in payment_map:
            e = _ev(cid, "Zahlung eingegangen", payment_map[cid])
            if e:
                events.append(e)

        # 6. Sentinel: offer created but no invoice after 90+ days — stalled
        if cid in offer_map and cid not in invoiced_projects:
            offer_ts = _clean(offer_map[cid])
            if offer_ts:
                events.append({
                    "project_id": cid,
                    "activity":   "Angebot nicht abgerechnet",
                    "timestamp":  _fmt(offer_ts + pd.Timedelta(days=2)),
                })

    return pd.DataFrame(events)


# ── Registry ──────────────────────────────────────────────────────────────────

_REGISTRY: Dict[str, Dict[str, Any]] = {
    "pm_Falkner_finance": {
        "label":                "Rechnungs- & Zahlungskreislauf",
        "builder":              _build_finance,
        "process_type":         "Financial",
        "description":          (
            "Invoice lifecycle per Rechnungsnummer: typed invoice creation "
            "(Abschlags-, Schluss-, Rechnung, Gutschrift) through to payment receipt. "
            "Unpaid invoices surface as dead-end 'Rechnung offen' nodes."
        ),
        "dependency_threshold": 0.5,
        "case_id_column":       "invoice_id",
        "anchor_table":         "modul_invoice_important",
        "activity_table_count": 2,
    },
    "pm_Falkner_project_lifecycle": {
        "label":                "Projektabwicklung (vollständig)",
        "builder":              _build_project_lifecycle,
        "process_type":         "Operations",
        "description":          (
            "Full project lifecycle: offer → project creation → first/last work day → "
            "invoice → payment. Stalled projects (offer but no invoice) surface as "
            "'Angebot nicht abgerechnet' dead-end paths."
        ),
        "dependency_threshold": 0.4,
        "case_id_column":       "project_id",
        "anchor_table":         "modul_project_important",
        "activity_table_count": 5,
    },
}

_CASE_ID_LABELS: Dict[str, str] = {
    "pm_Falkner_finance":            "Rechnungsnummer",
    "pm_Falkner_project_lifecycle":  "Projektnummer",
}


# ── Public API (mirrors pm_handcrafted and pm_handcrafted_Ahrenfeld) ──────────

def is_handcrafted(perspective_id: str) -> bool:
    return perspective_id in _REGISTRY


def get_pm_config(perspective_id: str) -> Optional[Dict[str, Any]]:
    entry = _REGISTRY.get(perspective_id)
    if not entry:
        return None
    return {k: v for k, v in entry.items() if k != "builder"}


def build_event_log(perspective_id: str) -> pd.DataFrame:
    entry = _REGISTRY.get(perspective_id)
    if not entry:
        raise ValueError(f"No Falkner handcrafted builder for '{perspective_id}'")
    builder: Callable = entry["builder"]
    conn = _get_conn()
    try:
        df = builder(conn)
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if df.empty:
        return pd.DataFrame(columns=["project_id", "activity", "timestamp"])
    df["project_id"] = df["project_id"].astype(str)
    df = df.dropna(subset=["timestamp"]).reset_index(drop=True)
    logger.info(
        "Falkner handcrafted event log '%s': %d events, %d cases, %d activities",
        perspective_id, len(df), df["project_id"].nunique(), df["activity"].nunique(),
    )
    return df


def as_perspective_json(partner: str = "Falkner") -> List[Dict[str, Any]]:
    out = []
    for pid, cfg in _REGISTRY.items():
        out.append({
            "perspective_id":         pid,
            "label":                  cfg["label"],
            "software_partner":       partner,
            "case_id_column":         cfg["case_id_column"],
            "case_id_label":          _CASE_ID_LABELS.get(pid),
            "anchor_table":           cfg["anchor_table"],
            "coverage":               cfg["activity_table_count"],
            "activity_table_count":   cfg["activity_table_count"],
            "activity_tables":        [],
            "confidence":             1.0,
            "notes": [
                f"Handcrafted PM perspective — {cfg['process_type']}",
                cfg["description"],
                f"Default dependency threshold: {cfg['dependency_threshold']}",
            ],
            "_detection_method": "handcrafted",
            "pm_config": {
                "dependency_threshold": cfg["dependency_threshold"],
                "process_type":         cfg["process_type"],
                "description":          cfg["description"],
            },
        })
    return out
