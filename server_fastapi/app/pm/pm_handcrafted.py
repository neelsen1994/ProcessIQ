"""
Hand-crafted process event log builders for Reiter & Vogt Bau.

These 7 perspectives bypass the auto-detected `activity_tables` spec and
execute purpose-built multi-table SQL validated during exploratory research.
They are identified in perspectives.json by ``_detection_method == "handcrafted"``.

Each public builder returns a DataFrame with columns:
  project_id  (str)  — case identifier
  activity    (str)  — activity label
  timestamp   (str)  — "YYYY-MM-DD HH:MM:SS+0000"
"""
from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

from app.db.connection import get_connection

logger = logging.getLogger(__name__)


def _engine() -> str:
    return (os.getenv("DB_ENGINE", "postgres") or "postgres").lower()


def _Ahrenfeld_module():
    """Lazy import to avoid a circular load when Postgres-only deployments
    don't need the Firebird helpers."""
    from app.pm import pm_handcrafted_Ahrenfeld as _gb
    return _gb


def _Falkner_module():
    """Lazy import for the Falkner (MySQL) handcrafted perspectives."""
    from app.pm import pm_handcrafted_Falkner as _bn
    return _bn


def _owning_module(perspective_id: str):
    """Return the handcrafted module that owns ``perspective_id``.

    Dispatches to pm_handcrafted_Ahrenfeld (Firebird) or pm_handcrafted_Falkner
    (MySQL) when appropriate; everything else stays in this module's Postgres
    registry. Returns ``None`` for unknown IDs.
    """
    if perspective_id in _REGISTRY:
        return None  # local (Postgres / K&S) registry
    try:
        gb = _Ahrenfeld_module()
        if perspective_id in gb._REGISTRY:
            return gb
    except Exception:  # noqa: BLE001 — optional Firebird helpers
        pass
    try:
        bn = _Falkner_module()
        if perspective_id in bn._REGISTRY:
            return bn
    except Exception:  # noqa: BLE001 — optional MySQL helpers
        pass
    return False  # no registry owns this id


def active_registry() -> Dict[str, Dict[str, Any]]:
    """Union of all handcrafted registries (Postgres + Firebird + MySQL).

    Used by main.py prewarm and the perspectives listing endpoint. Each entry
    stays bound to its own builder, which opens the right engine internally,
    so a single backend instance can serve all partners.
    """
    merged: Dict[str, Dict[str, Any]] = dict(_REGISTRY)
    try:
        gb = _Ahrenfeld_module()
        for pid, cfg in gb._REGISTRY.items():
            if pid not in merged:
                merged[pid] = cfg
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping Ahrenfeld registry merge: %s", exc)
    try:
        bn = _Falkner_module()
        for pid, cfg in bn._REGISTRY.items():
            if pid not in merged:
                merged[pid] = cfg
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping Falkner registry merge: %s", exc)
    return merged

# ── Shared helpers ────────────────────────────────────────────────────────────

_JUNK = {pd.Timestamp("1899-12-30"), pd.Timestamp("1900-01-01"), pd.Timestamp("1900-01-02")}


def _clean(ts: Any) -> Optional[pd.Timestamp]:
    if ts is None or (isinstance(ts, float) and pd.isna(ts)):
        return None
    try:
        t = pd.Timestamp(ts)
    except Exception:
        return None
    if t in _JUNK or t.year < 2000 or t.year > 2040:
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


# ── Builder 1 — AR Invoice Lifecycle ─────────────────────────────────────────

def _build_ar_invoice(conn) -> pd.DataFrame:
    rows = _qry(conn, """
        SELECT rnummer, datum, buchungsda, faellig, lastpaydate, fibuuebertragen
        FROM t_rechnung
        WHERE datum IS NOT NULL AND datum > '2017-01-01'
          AND rnummer LIKE 'HW-%'
    """)
    events: List[Dict] = []
    for r in rows:
        cid = str(r["rnummer"])
        for col, lbl in [
            ("datum",       "Rechnung erstellt"),
            ("buchungsda",  "Rechnung gebucht"),
            ("faellig",     "Zahlung fällig"),
            ("lastpaydate", "Zahlung eingegangen"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        # FIBU transfer is a flag — map it onto the booking date timestamp
        if r.get("fibuuebertragen") == "T":
            e = _ev(cid, "An FIBU übergeben", r.get("buchungsda"))
            if e:
                events.append(e)
    return pd.DataFrame(events)


# ── Builder 2 — Project Delivery / Execution ──────────────────────────────────

def _build_project_delivery(conn) -> pd.DataFrame:
    events: List[Dict] = []

    for r in _qry(conn, """
        SELECT objektnr, datum, druckdatum, ausfuehrung
        FROM t_dokumente
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """):
        cid = r["objektnr"]
        for col, lbl in [
            ("datum",       "Dokument erstellt"),
            ("druckdatum",  "Dokument gedruckt"),
            ("ausfuehrung", "Ausführungsdatum gesetzt"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)

    for r in _qry(conn, """
        SELECT objektnr, baustart, bauende
        FROM t_lohnvorgang
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """):
        cid = r["objektnr"]
        for col, lbl in [
            ("baustart", "Baubeginn"),
            ("bauende",  "Bauende"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)

    for r in _qry(conn, """
        SELECT objektnr, datum, lastpaydate
        FROM t_rechnung
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """):
        cid = r["objektnr"]
        for col, lbl in [
            ("datum",       "Rechnung gestellt"),
            ("lastpaydate", "Rechnung bezahlt"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)

    return pd.DataFrame(events)


# ── Builder 2b — On-site Execution Phase (starts at Baubeginn) ───────────────
# Per business manager: "Projekt startet erst auf der Baustelle."
# Pre-site work (document creation, planning) is excluded.
# Only objects that have at least one Baubeginn entry are included as cases.

def _build_project_execution(conn) -> pd.DataFrame:
    events: List[Dict] = []

    labor = _qry(conn, """
        SELECT objektnr,
               MIN(baustart) AS baustart,
               MAX(bauende)  AS bauende
        FROM t_lohnvorgang
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND baustart IS NOT NULL
          AND datum > '2020-01-01' AND datum < '2027-01-01'
        GROUP BY objektnr
    """)

    on_site_ids: set = set()
    for r in labor:
        cid = str(r["objektnr"])
        on_site_ids.add(cid)
        for col, lbl in [
            ("baustart", "Baubeginn"),
            ("bauende",  "Bauende"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)

    for r in _qry(conn, """
        SELECT objektnr, datum, lastpaydate
        FROM t_rechnung
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """):
        cid = str(r["objektnr"])
        if cid not in on_site_ids:
            continue
        for col, lbl in [
            ("datum",       "Rechnung gestellt"),
            ("lastpaydate", "Rechnung bezahlt"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)

    return pd.DataFrame(events)


# ── Builder 3 — Quote-to-Order Conversion ─────────────────────────────────────

def _build_quote_to_order(conn) -> pd.DataFrame:
    doc_rows = _qry(conn, """
        SELECT dokumentnr, kundennr, objektnr, datum, druckdatum, ausfuehrung
        FROM t_dokumente
        WHERE datei = 4
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """)
    inv_map: Dict[tuple, Any] = {
        (r["kundennr"], r["objektnr"]): r["inv_date"]
        for r in _qry(conn, """
            SELECT kundennr, objektnr, MIN(datum) AS inv_date
            FROM t_rechnung
            WHERE datum > '2018-01-01'
            GROUP BY kundennr, objektnr
        """)
    }

    events: List[Dict] = []
    for r in doc_rows:
        cid = str(r["dokumentnr"])
        key = (r["kundennr"], r["objektnr"])
        for col, lbl in [
            ("datum",       "Angebot erstellt"),
            ("druckdatum",  "Angebot versandt"),
            ("ausfuehrung", "Ausführung geplant"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        if key in inv_map:
            e = _ev(cid, "Auftrag gewonnen — Rechnung gestellt", inv_map[key])
            if e:
                events.append(e)
        else:
            base = _clean(r.get("datum"))
            if base:
                events.append({
                    "project_id": cid,
                    "activity":   "Angebot nicht konvertiert",
                    "timestamp":  _fmt(base + pd.Timedelta(days=1)),
                })
    return pd.DataFrame(events)


# ── Builder 4 — Supplier Payment (AP Lifecycle) ───────────────────────────────

def _build_supplier_payment(conn) -> pd.DataFrame:
    rows = _qry(conn, """
        SELECT ilfdnr, eingangsdatum, faellig, zahldatum
        FROM t_verbindl
        WHERE eingangsdatum IS NOT NULL
          AND eingangsdatum > '2020-01-01' AND eingangsdatum < '2027-01-01'
    """)
    events: List[Dict] = []
    for r in rows:
        cid = str(r["ilfdnr"])
        for col, lbl in [
            ("eingangsdatum", "Lieferantenrechnung eingegangen"),
            ("faellig",       "Zahlung fällig"),
            ("zahldatum",     "Rechnung bezahlt"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        if not _clean(r.get("zahldatum")):
            due = _clean(r.get("faellig"))
            if due:
                events.append({
                    "project_id": cid,
                    "activity":   "Rechnung noch offen",
                    "timestamp":  _fmt(due + pd.Timedelta(days=1)),
                })
    return pd.DataFrame(events)


# ── Builder 5 — Staged Billing ────────────────────────────────────────────────

_BILLING_TYPE = {
    "A": "Abschlagsrechnung",
    "S": "Schlussrechnung",
    "R": "Reguläre Rechnung",
    "X": "Gutschrift",
}


def _build_staged_billing(conn) -> pd.DataFrame:
    rows = _qry(conn, """
        SELECT kundennr, objektnr, typ, datum, lastpaydate
        FROM t_rechnung
        WHERE typ IN ('A','S','R','X')
          AND datum > '2017-01-01' AND datum < '2027-01-01'
          AND objektnr IS NOT NULL AND objektnr != ''
        ORDER BY kundennr, objektnr, datum
    """)
    events: List[Dict] = []
    for r in rows:
        cid = f"{r['kundennr']}-{r['objektnr']}"
        for col, lbl in [
            ("datum",       _BILLING_TYPE.get(r["typ"], "Invoice")),
            ("lastpaydate", "Zahlung eingegangen"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
    return pd.DataFrame(events)


# ── Builder 6 — Workforce Time Tracking ──────────────────────────────────────

def _build_workforce(conn) -> pd.DataFrame:
    planned: set = set()
    for r in _qry(conn, """
        SELECT mitarbeiter, datum FROM t_planung2
        WHERE datum > '2024-01-01' AND datum < '2027-01-01'
          AND mitarbeiter IS NOT NULL
    """):
        ts = _clean(r.get("datum"))
        if ts:
            planned.add((str(r["mitarbeiter"]), ts.date()))

    labor = _qry(conn, """
        SELECT mitarbeiter, datum, baustart, bauende
        FROM t_lohnvorgang
        WHERE datum > '2024-01-01' AND datum < '2027-01-01'
          AND mitarbeiter IS NOT NULL
          AND kundennr NOT IN ('Urlaub','Krank','Kurzarbeit','Elternzeit','Feiertag')
    """)
    events: List[Dict] = []
    for r in labor:
        emp = str(r["mitarbeiter"])
        datum = _clean(r.get("datum"))
        if not datum:
            continue
        cid = f"emp{emp}"
        if (emp, datum.date()) in planned:
            events.append({
                "project_id": cid,
                "activity":   "Arbeit eingeplant",
                "timestamp":  _fmt(datum - pd.Timedelta(hours=1)),
            })
        for col, lbl in [("baustart", "Arbeit begonnen"), ("bauende", "Arbeit abgeschlossen")]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        events.append({
            "project_id": cid,
            "activity":   "Stunden erfasst",
            "timestamp":  _fmt(datum + pd.Timedelta(hours=23)),
        })
    return pd.DataFrame(events)


# ── Builder 7 — Procurement (Goods Receipt) ───────────────────────────────────

_MOVEMENT_TYPE = {
    "R": "Wareneingang",
    "0": "Lagerkorrektur",
    "1": "Umlagerung",
    "4": "Rücklieferung",
    "8": "Inventur",
    "9": "Abschreibung",
}


def _build_procurement(conn) -> pd.DataFrame:
    rows = _qry(conn, """
        SELECT artikelnr, datum AS receipt_date, art, liefernr, bestellt
        FROM t_lagervorgang
        WHERE datum > '2020-01-01' AND datum < '2027-01-01'
          AND artikelnr IS NOT NULL AND artikelnr != ''
    """)
    supp: Dict[str, Any] = {
        s["liefernr"]: s
        for s in _qry(conn, """
            SELECT liefernr,
                   MIN(eingangsdatum) AS inv_date,
                   MIN(zahldatum)     AS pay_date
            FROM t_verbindl
            WHERE eingangsdatum > '2020-01-01'
            GROUP BY liefernr
        """)
    }
    events: List[Dict] = []
    for r in rows:
        cid = str(r["artikelnr"])
        ts = _clean(r.get("receipt_date"))
        if not ts:
            continue
        lbl = _MOVEMENT_TYPE.get(str(r.get("art") or ""), "Bewegung")
        events.append({"project_id": cid, "activity": lbl, "timestamp": _fmt(ts)})
        try:
            if r.get("bestellt") and float(r["bestellt"]) > 0:
                events.append({
                    "project_id": cid,
                    "activity":   "Bestellung aufgegeben",
                    "timestamp":  _fmt(ts - pd.Timedelta(days=1)),
                })
        except (TypeError, ValueError):
            pass
        s = supp.get(r.get("liefernr"))
        if s:
            for col, lbl2 in [
                ("inv_date", "Lieferantenrechnung eingegangen"),
                ("pay_date", "Lieferant bezahlt"),
            ]:
                e = _ev(cid, lbl2, s.get(col))
                if e:
                    events.append(e)
    return pd.DataFrame(events)


# ── Registry ──────────────────────────────────────────────────────────────────

_REGISTRY: Dict[str, Dict[str, Any]] = {
    "pm_ar_invoice": {
        "label":                "Ausgangsrechnungen (Debitoren)",
        "builder":              _build_ar_invoice,
        "process_type":         "Financial",
        "description":          (
            "Tracks customer invoices from creation through booking, accounting "
            "transfer, payment due date, and final payment receipt."
        ),
        "dependency_threshold": 0.5,
        "case_id_column":       "rnummer",
        "anchor_table":         "public.t_rechnung",
        "activity_table_count": 1,
    },
    "pm_project_delivery": {
        "label":                "Projektabwicklung / Ausführung",
        "builder":              _build_project_delivery,
        "process_type":         "Operations",
        "description":          (
            "End-to-end project lifecycle: document creation, printing, "
            "execution scheduling, on-site labor start/end, and invoicing."
        ),
        "dependency_threshold": 0.3,
        "case_id_column":       "objektnr",
        "anchor_table":         "public.t_dokumente",
        "activity_table_count": 3,
    },
    "pm_project_execution": {
        "label":                "Baustellenausführung (ab Baubeginn)",
        "builder":              _build_project_execution,
        "process_type":         "Operations",
        "description":          (
            "On-site execution phase per Objektnummer: starts at the first "
            "recorded labor day (Baubeginn), ends at last labor day (Bauende), "
            "then invoicing and payment. Pre-site work is excluded — duration "
            "is measured from Baubeginn per business requirement."
        ),
        "dependency_threshold": 0.4,
        "case_id_column":       "objektnr",
        "anchor_table":         "public.t_lohnvorgang",
        "activity_table_count": 2,
    },
    "pm_quote_to_order": {
        "label":                "Angebots-Auftrags-Konvertierung",
        "builder":              _build_quote_to_order,
        "process_type":         "Sales",
        "description":          (
            "Quote lifecycle: created, sent, execution planned — then either "
            "won (invoice raised) or not converted."
        ),
        "dependency_threshold": 0.4,
        "case_id_column":       "dokumentnr",
        "anchor_table":         "public.t_dokumente",
        "activity_table_count": 2,
    },
    "pm_supplier_payment": {
        "label":                "Lieferantenzahlung (Kreditoren)",
        "builder":              _build_supplier_payment,
        "process_type":         "Financial",
        "description":          (
            "Accounts payable lifecycle: supplier invoice received, "
            "payment due, then paid or still open."
        ),
        "dependency_threshold": 0.5,
        "case_id_column":       "ilfdnr",
        "anchor_table":         "public.t_verbindl",
        "activity_table_count": 1,
    },
    "pm_workforce": {
        "label":                "Arbeitszeiterfassung",
        "builder":              _build_workforce,
        "process_type":         "HR / Operations",
        "description":          (
            "Employee daily work cycle: scheduled → started on site → "
            "completed → hours logged. Compares planned vs actual."
        ),
        "dependency_threshold": 0.3,
        "case_id_column":       "mitarbeiter",
        "anchor_table":         "public.t_lohnvorgang",
        "activity_table_count": 2,
    },
    "pm_procurement": {
        "label":                "Beschaffung (Wareneingang)",
        "builder":              _build_procurement,
        "process_type":         "Supply Chain",
        "description":          (
            "Material procurement lifecycle: order placed, goods received, "
            "supplier invoice received, supplier paid."
        ),
        "dependency_threshold": 0.3,
        "case_id_column":       "artikelnr",
        "anchor_table":         "public.t_lagervorgang",
        "activity_table_count": 2,
    },
}


# Human-meaningful name for the case-id of each perspective — drives the
# "Case-ID" dropdown label in the Gantt/timeline view (e.g. the AR-invoice
# perspective is keyed by a Rechnungsnummer, not an opaque "rnummer").
_CASE_ID_LABELS: Dict[str, str] = {
    "pm_ar_invoice":        "Rechnungsnummer",
    "pm_project_delivery":  "Objektnummer",
    "pm_project_execution": "Objektnummer",
    "pm_quote_to_order":    "Dokumentnummer",
    "pm_supplier_payment":  "Eingangsrechnungsnr.",
    "pm_workforce":         "Mitarbeiter",
    "pm_procurement":       "Artikelnummer",
}


# ── Public API ────────────────────────────────────────────────────────────────

def is_handcrafted(perspective_id: str) -> bool:
    """True if perspective_id belongs to *either* handcrafted registry."""
    mod = _owning_module(perspective_id)
    if mod is False:
        return False
    if mod is None:
        return perspective_id in _REGISTRY
    return True


def get_pm_config(perspective_id: str) -> Optional[Dict[str, Any]]:
    """Return metadata dict for a handcrafted perspective (no builder fn)."""
    mod = _owning_module(perspective_id)
    if mod is False:
        return None
    if mod is not None:
        return mod.get_pm_config(perspective_id)
    entry = _REGISTRY.get(perspective_id)
    if not entry:
        return None
    return {k: v for k, v in entry.items() if k != "builder"}


def build_event_log(perspective_id: str) -> pd.DataFrame:
    """Build the event log DataFrame for a handcrafted perspective.

    Dispatches by perspective_id (not by env-level DB_ENGINE), so a single
    backend instance can serve K&S (Postgres) and Ahrenfeld (Firebird) at
    the same time. Each module opens its own engine-specific connection.
    """
    mod = _owning_module(perspective_id)
    if mod is False:
        raise ValueError(f"No handcrafted builder for perspective '{perspective_id}'")
    if mod is not None:
        return mod.build_event_log(perspective_id)
    entry = _REGISTRY[perspective_id]
    builder: Callable = entry["builder"]
    conn = get_connection(engine="postgres")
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
        "Handcrafted event log '%s': %d events, %d cases, %d activities",
        perspective_id, len(df), df["project_id"].nunique(), df["activity"].nunique(),
    )
    return df


def as_perspective_json(partner: str = "Reiter & Vogt Bau") -> List[Dict[str, Any]]:
    """Return perspective dicts in the same schema as perspectives.json.

    Only this module's (Postgres / K&S) entries are returned. Use
    ``pm_handcrafted_Ahrenfeld.as_perspective_json()`` for the Firebird side
    and merge them in the listing endpoint.
    """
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
            "activity_tables":        [],   # bypassed — handled by custom builder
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
