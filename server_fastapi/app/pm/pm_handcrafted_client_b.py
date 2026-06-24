"""
Hand-crafted process event log builders for Client B (Firebird).

Sibling module to ``pm_handcrafted`` (which targets Client A / Postgres).
Engine-aware dispatch in ``pm_handcrafted._get_active_registry()`` selects this
registry whenever ``DB_ENGINE=firebird``.

Each public builder returns a DataFrame with columns:
  project_id  (str)  — case identifier
  activity    (str)  — activity label
  timestamp   (str)  — "YYYY-MM-DD HH:MM:SS+0000"

All builders run their SQL via ``docker exec isql`` since the FirebirdConnection
wrapper does not expose a real DB-API cursor.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

from app.db.connection import FirebirdConnection, get_connection
from app.db.firebird_schema import _parse_isql_output, _run_isql

logger = logging.getLogger(__name__)


# ── Shared helpers ────────────────────────────────────────────────────────────

_JUNK = {pd.Timestamp("1899-12-30"), pd.Timestamp("1900-01-01"), pd.Timestamp("1900-01-02")}


def _clean(ts: Any) -> Optional[pd.Timestamp]:
    if ts is None or (isinstance(ts, float) and pd.isna(ts)):
        return None
    if isinstance(ts, str) and ts.strip() in ("", "<null>"):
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


def _fb_params(conn: FirebirdConnection) -> Dict[str, Any]:
    return {
        "container": conn.container,
        "host":      conn.host,
        "port":      conn.port,
        "db_path":   conn.db_path,
        "user":      conn.user,
        "password":  conn.password,
    }


def _qry(conn: FirebirdConnection, sql: str) -> List[Dict[str, Any]]:
    """Execute one SQL statement via isql, return list of {col: val} dicts."""
    output = _run_isql(sql, **_fb_params(conn))
    cols, rows = _parse_isql_output(output)
    if not cols:
        return []
    return [dict(zip(cols, row)) for row in rows]


def _ev(cid: str, label: str, ts_raw: Any) -> Optional[Dict[str, str]]:
    ts = _clean(ts_raw)
    if ts is None:
        return None
    return {"project_id": cid, "activity": label, "timestamp": _fmt(ts)}


def _to_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ── Builder 1 — Order State Machine (ORDERSCHANGELOG) ────────────────────────

def _fetch_order_changelog(conn: FirebirdConnection):
    """Shared query for Builder 1a and 1b — returns (transitions, bookends)."""
    transitions = _qry(conn, """
        SELECT
          ocl.OCL_ORD_ID         AS ORD_ID,
          ocl.OCL_TIMESTAMP      AS TS,
          o_old.ORS_NAME         AS OLD_S,
          o_new.ORS_NAME         AS NEW_S,
          t_old.ORT_DISPLAYNAME  AS OLD_T,
          t_new.ORT_DISPLAYNAME  AS NEW_T
        FROM ORDERSCHANGELOG ocl
        LEFT JOIN ORDERSTATUS o_old ON o_old.ORS_ID = ocl.OCL_ORS_ID_OLD
        LEFT JOIN ORDERSTATUS o_new ON o_new.ORS_ID = ocl.OCL_ORS_ID_NEW
        LEFT JOIN ORDERTYPES  t_old ON t_old.ORT_ID = ocl.OCL_ORT_ID_OLD
        LEFT JOIN ORDERTYPES  t_new ON t_new.ORT_ID = ocl.OCL_ORT_ID_NEW
        WHERE ocl.OCL_ORD_ID IS NOT NULL
          AND ocl.OCL_TIMESTAMP IS NOT NULL
    """)
    bookends = _qry(conn, """
        SELECT ORD_ID, ORD_CREATIONDATE AS CRE, ORD_ARCHIVINGDATE AS ARCH
        FROM ORDERS
        WHERE ORD_CREATIONDATE IS NOT NULL
    """)
    return transitions, bookends


def _build_order_status(conn: FirebirdConnection) -> pd.DataFrame:
    """
    Status-only view: one event per status change in ORDERSCHANGELOG
    (Planung, Termin vereinbart, Auftrag in Arbeit, …), bookended with
    'Auftrag erstellt' / 'Auftrag archiviert' from ORDERS.
    Typ (order-type) transitions are excluded so the graph stays clean.
    """
    transitions, bookends = _fetch_order_changelog(conn)
    events: List[Dict] = []

    for r in bookends:
        cid = str(r["ORD_ID"])
        e = _ev(cid, "Auftrag erstellt", r.get("CRE"))
        if e:
            events.append(e)
        e = _ev(cid, "Auftrag archiviert", r.get("ARCH"))
        if e:
            events.append(e)

    for r in transitions:
        cid = str(r["ORD_ID"])
        new_s = r.get("NEW_S")
        old_s = r.get("OLD_S")
        if new_s and new_s != old_s:
            e = _ev(cid, f"Status: {new_s}", r.get("TS"))
            if e:
                events.append(e)

    return pd.DataFrame(events)


def _build_order_type_changes(conn: FirebirdConnection) -> pd.DataFrame:
    """
    Typ-only view: one event per order-type change in ORDERSCHANGELOG
    (Angebot → Auftrag conversions and other type shifts), bookended with
    'Auftrag erstellt' / 'Auftrag archiviert' from ORDERS.
    Status transitions are excluded so only type-change patterns are visible.
    """
    transitions, bookends = _fetch_order_changelog(conn)
    events: List[Dict] = []

    for r in bookends:
        cid = str(r["ORD_ID"])
        e = _ev(cid, "Auftrag erstellt", r.get("CRE"))
        if e:
            events.append(e)
        e = _ev(cid, "Auftrag archiviert", r.get("ARCH"))
        if e:
            events.append(e)

    for r in transitions:
        cid = str(r["ORD_ID"])
        new_t = r.get("NEW_T")
        old_t = r.get("OLD_T")
        if new_t and new_t != old_t:
            label = f"Typ: {old_t} → {new_t}" if old_t else f"Typ gesetzt: {new_t}"
            e = _ev(cid, label, r.get("TS"))
            if e:
                events.append(e)

    return pd.DataFrame(events)


def _build_order_lifecycle(conn: FirebirdConnection) -> pd.DataFrame:
    """
    Combined view: both Status and Typ events together (original behaviour).
    Kept for backwards compatibility; prefer the split perspectives for analysis.
    """
    transitions, bookends = _fetch_order_changelog(conn)
    events: List[Dict] = []

    for r in bookends:
        cid = str(r["ORD_ID"])
        e = _ev(cid, "Auftrag erstellt", r.get("CRE"))
        if e:
            events.append(e)
        e = _ev(cid, "Auftrag archiviert", r.get("ARCH"))
        if e:
            events.append(e)

    for r in transitions:
        cid = str(r["ORD_ID"])
        ts = r.get("TS")
        new_s = r.get("NEW_S")
        old_s = r.get("OLD_S")
        new_t = r.get("NEW_T")
        old_t = r.get("OLD_T")
        if new_s and new_s != old_s:
            e = _ev(cid, f"Status: {new_s}", ts)
            if e:
                events.append(e)
        if new_t and new_t != old_t:
            label = f"Typ: {old_t} → {new_t}" if old_t else f"Typ gesetzt: {new_t}"
            e = _ev(cid, label, ts)
            if e:
                events.append(e)

    return pd.DataFrame(events)


# ── Builder 2 — AR Invoice + Dunning (CUSTOMERINVOICE) ───────────────────────

def _build_ar_invoice(conn: FirebirdConnection) -> pd.DataFrame:
    invoices = _qry(conn, """
        SELECT
          CIN_ID,
          CIN_CREATED            AS CRE,
          CIN_INVOICEDATE        AS INV,
          CIN_AD_DATE            AS DUE1,
          CIN_AD_DATE2           AS DUE2,
          CIN_CASHDISCOUNTDATE1  AS CD1,
          CIN_CASHDISCOUNTDATE2  AS CD2,
          CIN_CASHDISCOUNTDATE3  AS CD3,
          CIN_VALUTADATE         AS VAL,
          CIN_DATEOFPAYMENT      AS PAID,
          CIN_CLOSEDATE          AS CLOSED
        FROM CUSTOMERINVOICE
        WHERE CIN_INVOICEDATE IS NOT NULL
          AND CIN_INVOICEDATE > '2017-01-01'
    """)
    payments = _qry(conn, """
        SELECT CPA_CIN_ID AS CIN_ID, CPA_DATE AS PAY_DATE
        FROM CUSTOMERPAYMENTS
        WHERE CPA_CIN_ID IS NOT NULL AND CPA_DATE IS NOT NULL
    """)
    reminders = _qry(conn, """
        SELECT
          cri.CRI_CIN_ID         AS CIN_ID,
          cri.CRI_DATE           AS RDATE,
          rdf.REM_SEQUENCE       AS LEVEL,
          rdf.REM_NAME           AS RNAME
        FROM CUST_INV_REMINDS cri
        LEFT JOIN REMINDERDEF rdf ON rdf.REM_ID = cri.CRI_REM_ID
        WHERE cri.CRI_CIN_ID IS NOT NULL AND cri.CRI_DATE IS NOT NULL
    """)

    pay_by_inv: Dict[str, List[Any]] = defaultdict(list)
    for r in payments:
        pay_by_inv[str(r["CIN_ID"])].append(r["PAY_DATE"])

    rem_by_inv: Dict[str, List[Dict]] = defaultdict(list)
    for r in reminders:
        rem_by_inv[str(r["CIN_ID"])].append(r)

    events: List[Dict] = []
    for r in invoices:
        cid = str(r["CIN_ID"])
        for col, lbl in [
            ("CRE",    "Rechnung entworfen"),
            ("INV",    "Rechnung ausgestellt"),
            ("CD1",    "Skonto-Frist 1 endet"),
            ("CD2",    "Skonto-Frist 2 endet"),
            ("CD3",    "Skonto-Frist 3 endet"),
            ("DUE1",   "Zahlung fällig"),
            ("DUE2",   "Letzte Zahlung fällig"),
            ("VAL",    "Valutadatum"),
            ("PAID",   "Zahlung verbucht"),
            ("CLOSED", "Rechnung geschlossen"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        for pd_ts in pay_by_inv.get(cid, []):
            e = _ev(cid, "Zahlung eingegangen", pd_ts)
            if e:
                events.append(e)
        for rem in rem_by_inv.get(cid, []):
            level = _to_int(rem.get("LEVEL"))
            label = (
                f"Mahnstufe {level}" if level
                else f"Mahnung ({rem.get('RNAME') or 'Erinnerung'})"
            )
            e = _ev(cid, label, rem.get("RDATE"))
            if e:
                events.append(e)

    return pd.DataFrame(events)


# ── Builder 3 — AP Invoice + Skonto (SUPPLIERINVOICE) ────────────────────────

def _build_ap_invoice(conn: FirebirdConnection) -> pd.DataFrame:
    invoices = _qry(conn, """
        SELECT
          SIN_ID,
          SIN_INBOXDATE          AS INBOX,
          SIN_INVOICEDATE        AS INV,
          SIN_AD_DATE            AS DUE1,
          SIN_AD_DATE2           AS DUE2,
          SIN_CASHDISCOUNTDATE1  AS CD1,
          SIN_CASHDISCOUNTDATE2  AS CD2,
          SIN_CASHDISCOUNTDATE3  AS CD3,
          SIN_VALUTADATE         AS VAL
        FROM SUPPLIERINVOICE
        WHERE SIN_INBOXDATE IS NOT NULL
          AND SIN_INBOXDATE > '2017-01-01'
    """)
    payments = _qry(conn, """
        SELECT SPA_SIN_ID AS SIN_ID, SPA_DATE AS PAY_DATE
        FROM SUPPLIERPAYMENTS
        WHERE SPA_SIN_ID IS NOT NULL AND SPA_DATE IS NOT NULL
    """)

    pay_by_inv: Dict[str, List[Any]] = defaultdict(list)
    for r in payments:
        pay_by_inv[str(r["SIN_ID"])].append(r["PAY_DATE"])

    events: List[Dict] = []
    for r in invoices:
        cid = str(r["SIN_ID"])
        for col, lbl in [
            ("INBOX", "Lieferantenrechnung eingegangen"),
            ("INV",   "Rechnung gebucht"),
            ("CD1",   "Skonto-Frist 1 endet"),
            ("CD2",   "Skonto-Frist 2 endet"),
            ("CD3",   "Skonto-Frist 3 endet"),
            ("DUE1",  "Zahlung fällig"),
            ("DUE2",  "Letzte Zahlung fällig"),
            ("VAL",   "Valutadatum"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        for pd_ts in pay_by_inv.get(cid, []):
            e = _ev(cid, "Zahlung freigegeben", pd_ts)
            if e:
                events.append(e)

    return pd.DataFrame(events)


# ── Builder 4 — Procurement Chain (ORDERINGS) ─────────────────────────────────

def _build_procurement_chain(conn: FirebirdConnection) -> pd.DataFrame:
    """
    Supplier invoice link in Client B is denormalised — the structural FK
    OPS_SUP_ID is only populated on ~26 / 23k POs. The reliable join is the
    PO number text: SUPPLIERINVOICE.SIN_ORDER_ONS_NR ↔ ORDERINGS.ONS_NR
    (~10.5k matches). One PO can carry multiple invoices and one invoice can
    cover multiple PO numbers — that's a real procurement reality and we let
    Heuristics Miner see all events.
    """
    pos = _qry(conn, """
        SELECT
          ONS_ID,
          ONS_NR,
          ONS_CREATIONDATE     AS CRE,
          ONS_QUOTATIONDATE    AS QUO,
          ONS_DELIVERYDATEREQ  AS DREQ,
          ONS_DELIVERYDATEGIV  AS DGIV,
          ONS_DELIVERYDATE     AS DACT
        FROM ORDERINGS
        WHERE ONS_CREATIONDATE IS NOT NULL
          AND ONS_CREATIONDATE > '2017-01-01'
    """)
    stock_recv = _qry(conn, """
        SELECT STR_ONS_ID AS ONS_ID, STR_DATE AS RDATE
        FROM STOCKTRACKING
        WHERE STR_ONS_ID IS NOT NULL AND STR_DATE IS NOT NULL
    """)
    sup_inv = _qry(conn, """
        SELECT SIN_ID, SIN_ORDER_ONS_NR AS ONS_NR,
               SIN_INBOXDATE  AS INBOX,
               SIN_VALUTADATE AS VAL
        FROM SUPPLIERINVOICE
        WHERE SIN_ORDER_ONS_NR IS NOT NULL AND SIN_INBOXDATE IS NOT NULL
    """)
    sup_pay = _qry(conn, """
        SELECT SPA_SIN_ID AS SIN_ID, SPA_DATE AS PAY_DATE
        FROM SUPPLIERPAYMENTS
        WHERE SPA_SIN_ID IS NOT NULL AND SPA_DATE IS NOT NULL
    """)

    recv_by_ons: Dict[str, List[Any]] = defaultdict(list)
    for r in stock_recv:
        recv_by_ons[str(r["ONS_ID"])].append(r["RDATE"])

    inv_by_nr: Dict[str, List[Dict]] = defaultdict(list)
    for r in sup_inv:
        key = (r.get("ONS_NR") or "").strip()
        if key:
            inv_by_nr[key].append(r)

    pay_by_inv: Dict[str, List[Any]] = defaultdict(list)
    for r in sup_pay:
        pay_by_inv[str(r["SIN_ID"])].append(r["PAY_DATE"])

    events: List[Dict] = []
    for r in pos:
        cid = str(r["ONS_ID"])
        nr = (r.get("ONS_NR") or "").strip()
        for col, lbl in [
            ("CRE",  "Bestellung erstellt"),
            ("QUO",  "Angebot eingegangen"),
            ("DREQ", "Lieferung angefordert"),
            ("DGIV", "Lieferung zugesagt"),
            ("DACT", "Lieferung auf Bestellung erfasst"),
        ]:
            e = _ev(cid, lbl, r.get(col))
            if e:
                events.append(e)
        for rd in recv_by_ons.get(cid, []):
            e = _ev(cid, "Wareneingang ins Lager", rd)
            if e:
                events.append(e)
        for inv in inv_by_nr.get(nr, []):
            e = _ev(cid, "Lieferantenrechnung eingegangen", inv.get("INBOX"))
            if e:
                events.append(e)
            e = _ev(cid, "Lieferantenrechnung Valutadatum", inv.get("VAL"))
            if e:
                events.append(e)
            sin_id = str(inv["SIN_ID"]) if inv.get("SIN_ID") is not None else None
            if sin_id:
                for pd_ts in pay_by_inv.get(sin_id, []):
                    e = _ev(cid, "Lieferant bezahlt", pd_ts)
                    if e:
                        events.append(e)

    return pd.DataFrame(events)


# ── Builder 5 — Workforce (TIMERECORDS) ───────────────────────────────────────

def _build_workforce_bde(conn: FirebirdConnection) -> pd.DataFrame:
    """
    Daily shift per employee. Case = "emp{EMP_ID}-{YYYY-MM-DD}". One event per
    TIMERECORDS row (label = ACTIVITIES.AVT_NAME), plus a 'Shift Started' /
    'Shift Ended' bookend per day from the day's earliest/latest record.
    Activities anchored against TEM_DATE (the time-employee day) so the
    'shift' boundary is unambiguous.
    """
    rows = _qry(conn, """
        SELECT
          tem.TEM_EMP_ID    AS EMP_ID,
          tem.TEM_DATE      AS WORK_DATE,
          tir.TIR_FROM_TIME AS FT,
          tir.TIR_TO_TIME   AS TT,
          tir.TIR_CREATED   AS CRE,
          avt.AVT_NAME      AS ACTIVITY
        FROM TIMERECORDS tir
        JOIN TIMEEMPLOYEE tem ON tem.TEM_ID = tir.TIR_TEM_ID
        LEFT JOIN ACTIVITIES avt ON avt.AVT_ID = tir.TIR_AVT_ID
        WHERE tem.TEM_EMP_ID IS NOT NULL
          AND tem.TEM_DATE IS NOT NULL
          AND tir.TIR_FROM_TIME IS NOT NULL
          AND tem.TEM_DATE > '2020-01-01'
    """)

    events: List[Dict] = []
    by_case: Dict[str, List[pd.Timestamp]] = defaultdict(list)

    for r in rows:
        emp = r.get("EMP_ID")
        wd_raw = r.get("WORK_DATE")
        ft_raw = r.get("FT")
        tt_raw = r.get("TT")
        if emp is None or wd_raw is None or ft_raw is None:
            continue
        # Combine date + time into a timestamp.
        try:
            day = pd.Timestamp(wd_raw).normalize()
        except Exception:
            continue
        try:
            ft = pd.Timedelta(str(ft_raw))
        except Exception:
            continue
        from_ts = day + ft
        cid = f"emp{emp}-{day.date().isoformat()}"
        label = (r.get("ACTIVITY") or "Zeitbuchung").strip()

        ev = _ev(cid, label, from_ts)
        if ev:
            events.append(ev)
            by_case[cid].append(from_ts.tz_localize("UTC") if from_ts.tzinfo is None else from_ts)

        # Optional 'to' marker — only emit if it differs and parses.
        if tt_raw:
            try:
                tt = pd.Timedelta(str(tt_raw))
                to_ts = day + tt
                if to_ts > from_ts:
                    ev2 = _ev(cid, f"{label} (Ende)", to_ts)
                    if ev2:
                        events.append(ev2)
                        by_case[cid].append(
                            to_ts.tz_localize("UTC") if to_ts.tzinfo is None else to_ts
                        )
            except Exception:
                pass

    # Shift bookends — earliest/latest event per case ± 1 second so they sort
    # before/after the activity events in the same minute.
    for cid, stamps in by_case.items():
        first = min(stamps) - pd.Timedelta(seconds=1)
        last = max(stamps) + pd.Timedelta(seconds=1)
        events.append({"project_id": cid, "activity": "Schicht begonnen",
                       "timestamp": _fmt(first)})
        events.append({"project_id": cid, "activity": "Schicht beendet",
                       "timestamp": _fmt(last)})

    return pd.DataFrame(events)


# ── Builder 6 — Mobile Field (CRAFTNOTELOG) ───────────────────────────────────

def _build_field_craftsman(conn: FirebirdConnection) -> pd.DataFrame:
    """
    Per-order mobile-field activity stream. Activity label is derived from
    DOCUMENTGROUPS.DGS_NAME of the touched document, plus an 'OK' / 'Skipped'
    qualifier. Filtered to ≥ 2022 to keep the event count tractable
    (CRAFTNOTELOG holds ~977 k rows).
    """
    rows = _qry(conn, """
        SELECT
          cnl.CNL_ORD_ID        AS ORD_ID,
          cnl.CNL_TIME          AS TS,
          cnl.CNL_TIMES_OK      AS OK,
          cnl.CNL_TIMES_SKIPPED AS SK,
          dgs.DGS_NAME          AS DGS_NAME
        FROM CRAFTNOTELOG cnl
        LEFT JOIN DOCUMENTS doc ON doc.DOC_ID = cnl.CNL_DOC_ID
        LEFT JOIN DOCUMENTGROUPS dgs ON dgs.DGS_ID = doc.DOC_DGS_ID
        WHERE cnl.CNL_ORD_ID IS NOT NULL
          AND cnl.CNL_TIME IS NOT NULL
          AND cnl.CNL_TIME > '2022-01-01'
    """)

    events: List[Dict] = []
    for r in rows:
        cid = str(r["ORD_ID"])
        group = (r.get("DGS_NAME") or "Dokument").strip()
        ok = _to_int(r.get("OK")) or 0
        sk = _to_int(r.get("SK")) or 0
        if sk > 0 and ok == 0:
            label = f"{group} — Übersprungen"
        elif ok > 0 and sk == 0:
            label = f"{group} — OK erfasst"
        elif ok > 0 and sk > 0:
            label = f"{group} — Gemischt"
        else:
            label = f"{group} — Aufgerufen"
        e = _ev(cid, label, r.get("TS"))
        if e:
            events.append(e)
    return pd.DataFrame(events)


# ── Builder 7 — Delivery → Invoice → Payment per Order ───────────────────────

def _build_delivery_billing(conn: FirebirdConnection) -> pd.DataFrame:
    orders = _qry(conn, """
        SELECT
          ORD_ID,
          ORD_CREATIONDATE  AS CRE,
          ORD_AD_DATE       AS CONF,
          ORD_INVOICEDATE   AS INV,
          ORD_ARCHIVINGDATE AS ARCH
        FROM ORDERS
        WHERE ORD_CREATIONDATE IS NOT NULL
          AND ORD_CREATIONDATE > '2017-01-01'
    """)
    deliveries = _qry(conn, """
        SELECT
          dni.DNI_ORD_ID AS ORD_ID,
          dno.DNO_DATE        AS DDATE,
          dno.DNO_RECEIPTDATE AS RDATE
        FROM DELIVERYNOTEITEMS dni
        JOIN DELIVERYNOTES dno ON dno.DNO_ID = dni.DNI_DNO_ID
        WHERE dni.DNI_ORD_ID IS NOT NULL
          AND dno.DNO_DATE IS NOT NULL
    """)
    inv_pos = _qry(conn, """
        SELECT
          cip.CIP_ORD_ID         AS ORD_ID,
          cin.CIN_INVOICEDATE    AS INV_DATE,
          cit.CIT_NAME           AS CIT_NAME
        FROM CUSTOMERINVOICEPOS cip
        JOIN CUSTOMERINVOICE cin ON cin.CIN_ID = cip.CIP_CIN_ID
        LEFT JOIN CUSTOMERINVOICETYPES cit ON cit.CIT_ID = cin.CIN_CIT_ID
        WHERE cip.CIP_ORD_ID IS NOT NULL
          AND cin.CIN_INVOICEDATE IS NOT NULL
    """)
    payments = _qry(conn, """
        SELECT
          cip.CIP_ORD_ID AS ORD_ID,
          cpa.CPA_DATE   AS PAY_DATE
        FROM CUSTOMERPAYMENTS cpa
        JOIN CUSTOMERINVOICEPOS cip ON cip.CIP_CIN_ID = cpa.CPA_CIN_ID
        WHERE cip.CIP_ORD_ID IS NOT NULL
          AND cpa.CPA_DATE IS NOT NULL
    """)

    events: List[Dict] = []
    for r in orders:
        cid = str(r["ORD_ID"])
        e = _ev(cid, "Auftrag erstellt", r.get("CRE"));        events.append(e) if e else None
        e = _ev(cid, "Auftrag bestätigt", r.get("CONF"));     events.append(e) if e else None
        # ORD_INVOICEDATE is duplicated by the per-line invoice events below,
        # but keep it as a fallback when no CUSTOMERINVOICEPOS row links back.
        e = _ev(cid, "Rechnungsdatum gesetzt", r.get("INV"))
        if e:
            events.append(e)
        e = _ev(cid, "Auftrag archiviert", r.get("ARCH"));      events.append(e) if e else None

    seen_dni: set = set()
    for r in deliveries:
        cid = str(r["ORD_ID"])
        # Dedup multiple line items hitting the same delivery date.
        key = (cid, r.get("DDATE"))
        if key in seen_dni:
            continue
        seen_dni.add(key)
        e = _ev(cid, "Lieferschein erstellt", r.get("DDATE"))
        if e:
            events.append(e)
        e = _ev(cid, "Wareneingang bestätigt", r.get("RDATE"))
        if e:
            events.append(e)

    seen_inv: set = set()
    for r in inv_pos:
        cid = str(r["ORD_ID"])
        cit = (r.get("CIT_NAME") or "Standardrechnung").strip()
        key = (cid, r.get("INV_DATE"), cit)
        if key in seen_inv:
            continue
        seen_inv.add(key)
        e = _ev(cid, f"Rechnung — {cit}", r.get("INV_DATE"))
        if e:
            events.append(e)

    seen_pay: set = set()
    for r in payments:
        cid = str(r["ORD_ID"])
        key = (cid, r.get("PAY_DATE"))
        if key in seen_pay:
            continue
        seen_pay.add(key)
        e = _ev(cid, "Kundenzahlung eingegangen", r.get("PAY_DATE"))
        if e:
            events.append(e)

    return pd.DataFrame(events)


# ── Registry ──────────────────────────────────────────────────────────────────

_REGISTRY: Dict[str, Dict[str, Any]] = {
    "pm_client_b_order_status": {
        "label":                "Auftragsstatus-Verlauf",
        "builder":              _build_order_status,
        "process_type":         "Operations",
        "description":          (
            "Status-only order lifecycle from ORDERSCHANGELOG: every status "
            "transition (Planung → Termin vereinbart → Auftrag in Arbeit → "
            "Fertigungsstellungsanzeige → abgerechnet → Abgelegter Auftrag), "
            "bookended with creation and archiving. "
            "Order-type (Typ) changes are excluded for a cleaner graph."
        ),
        "dependency_threshold": 0.5,
        "case_id_column":       "ORD_ID",
        "anchor_table":         "firebird.ORDERS",
        "activity_table_count": 3,
    },
    "pm_client_b_order_type": {
        "label":                "Auftragstyp-Verlauf",
        "builder":              _build_order_type_changes,
        "process_type":         "Operations",
        "description":          (
            "Type-change order lifecycle from ORDERSCHANGELOG: every order-type "
            "transition (Angebot → Auftrag conversions and other type shifts), "
            "bookended with creation and archiving. "
            "Status changes are excluded so only type-conversion patterns are visible."
        ),
        "dependency_threshold": 0.4,
        "case_id_column":       "ORD_ID",
        "anchor_table":         "firebird.ORDERS",
        "activity_table_count": 2,
    },
    "pm_client_b_order_lifecycle": {
        "label":                "Auftragsstatus-Verlauf (Status + Typ)",
        "builder":              _build_order_lifecycle,
        "process_type":         "Operations",
        "description":          (
            "Combined order lifecycle: both status transitions and order-type "
            "changes from ORDERSCHANGELOG, bookended with creation and archiving. "
            "Use the split perspectives (Auftragsstatus-Verlauf / Auftragstyp-Verlauf) "
            "for cleaner, single-focus graphs."
        ),
        "dependency_threshold": 0.5,
        "case_id_column":       "ORD_ID",
        "anchor_table":         "firebird.ORDERS",
        "activity_table_count": 3,
    },
    "pm_client_b_ar_invoice": {
        "label":                "Ausgangsrechnung (mit Mahnung)",
        "builder":              _build_ar_invoice,
        "process_type":         "Financial",
        "description":          (
            "Customer-invoice lifecycle: drafted → issued → cash-discount "
            "windows → due → payment → close. Includes dunning levels "
            "(Mahnstufen) from CUST_INV_REMINDS so escalation patterns are "
            "discoverable."
        ),
        "dependency_threshold": 0.4,
        "case_id_column":       "CIN_ID",
        "anchor_table":         "firebird.CUSTOMERINVOICE",
        "activity_table_count": 3,
    },
    "pm_client_b_ap_invoice": {
        "label":                "Eingangsrechnung (mit Skonto)",
        "builder":              _build_ap_invoice,
        "process_type":         "Financial",
        "description":          (
            "Supplier-invoice lifecycle: received → booked → Skonto windows "
            "→ due → paid. Highlights cash-discount adherence (Skonto-Quote)."
        ),
        "dependency_threshold": 0.5,
        "case_id_column":       "SIN_ID",
        "anchor_table":         "firebird.SUPPLIERINVOICE",
        "activity_table_count": 2,
    },
    "pm_client_b_procurement": {
        "label":                "Beschaffungskette (Bestellung → WE → Zahlung)",
        "builder":              _build_procurement_chain,
        "process_type":         "Supply Chain",
        "description":          (
            "Purchase order through delivery to supplier payment: PO created, "
            "quotation, requested vs promised delivery dates, goods receipt "
            "(STOCKTRACKING), supplier invoice and payment."
        ),
        "dependency_threshold": 0.4,
        "case_id_column":       "ONS_ID",
        "anchor_table":         "firebird.ORDERINGS",
        "activity_table_count": 4,
    },
    "pm_client_b_workforce": {
        "label":                "Arbeitszeiterfassung (täglich)",
        "builder":              _build_workforce_bde,
        "process_type":         "HR / Operations",
        "description":          (
            "Per-employee per-day shift reconstructed from TIMERECORDS. "
            "Activity labels come from ACTIVITIES; bookended with synthetic "
            "Shift Started / Shift Ended."
        ),
        "dependency_threshold": 0.3,
        "case_id_column":       "emp{EMP_ID}-{date}",
        "anchor_table":         "firebird.TIMERECORDS",
        "activity_table_count": 2,
    },
    "pm_client_b_field_craftsman": {
        "label":                "Mobile Feldaktivität (CraftNote)",
        "builder":              _build_field_craftsman,
        "process_type":         "Operations / Field",
        "description":          (
            "Per-order mobile field log from CRAFTNOTELOG. Activity = "
            "DOCUMENTGROUPS name + OK/Skipped/Mixed qualifier. Reveals what "
            "actually happens on site versus the back-office order state."
        ),
        "dependency_threshold": 0.3,
        "case_id_column":       "ORD_ID",
        "anchor_table":         "firebird.CRAFTNOTELOG",
        "activity_table_count": 3,
    },
    "pm_client_b_delivery_billing": {
        "label":                "Lieferung → Rechnung → Zahlung (je Auftrag)",
        "builder":              _build_delivery_billing,
        "process_type":         "Sales / Financial",
        "description":          (
            "End-to-end revenue funnel per ORD_ID: confirmed, delivery note "
            "issued, goods receipt confirmed, invoice (typed: Standard / "
            "Abschlagsrechnung / Schlussrechnung / Storno) and payment."
        ),
        "dependency_threshold": 0.3,
        "case_id_column":       "ORD_ID",
        "anchor_table":         "firebird.ORDERS",
        "activity_table_count": 4,
    },
}


# Human-meaningful case-id name per perspective — drives the "Case-ID" dropdown
# label in the Gantt/timeline view.
_CASE_ID_LABELS: Dict[str, str] = {
    "pm_client_b_order_status":      "Auftragsnummer",
    "pm_client_b_order_type":        "Auftragsnummer",
    "pm_client_b_order_lifecycle":   "Auftragsnummer",
    "pm_client_b_ar_invoice":        "Ausgangsrechnungsnr.",
    "pm_client_b_ap_invoice":        "Eingangsrechnungsnr.",
    "pm_client_b_procurement":       "Bestellnummer",
    "pm_client_b_workforce":         "Mitarbeiter · Tag",
    "pm_client_b_field_craftsman":   "Auftragsnummer",
    "pm_client_b_delivery_billing":  "Auftragsnummer",
}


# ── Public API (mirrors pm_handcrafted) ───────────────────────────────────────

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
        raise ValueError(
            f"No handcrafted Client B builder for perspective '{perspective_id}'"
        )
    builder: Callable = entry["builder"]
    conn = get_connection(engine="firebird")
    if not isinstance(conn, FirebirdConnection):
        raise RuntimeError(
            "Expected a FirebirdConnection for Client B perspectives "
            f"(got {type(conn).__name__})."
        )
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
        "Client B handcrafted event log '%s': %d events, %d cases, %d activities",
        perspective_id, len(df), df["project_id"].nunique(), df["activity"].nunique(),
    )
    return df


def as_perspective_json(partner: str = "client_b") -> List[Dict[str, Any]]:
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
