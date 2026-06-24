"""
Temporary exploratory script: builds event logs from Client A DB
and runs the Heuristics Miner on 7 process types, saving one PNG each.

Processes:
  1. AR Invoice Lifecycle          (Financial)
  2. Project Delivery / Execution
  3. Quote-to-Order Conversion
  4. Supplier Payment (AP)
  5. Staged Billing (Abschlag → Schlussrechnung)
  6. Workforce Time Tracking
  7. Procurement (Goods Receipt)
"""

import os
import warnings
import psycopg2
import pandas as pd
import pm4py

warnings.filterwarnings("ignore")

# ── connection ───────────────────────────────────────────────────────────────

DB = dict(
    host=os.getenv("PGHOST"),
    port=int(os.getenv("PGPORT", "5432")),
    dbname=os.getenv("PGDATABASE"),
    user=os.getenv("PGUSER"),
    password=os.getenv("PGPASSWORD"),
)

OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "out", "process_mining")
os.makedirs(OUT_DIR, exist_ok=True)

CASE_COL = "case:concept:name"
ACT_COL  = "concept:name"
TS_COL   = "time:timestamp"

# ── helpers ──────────────────────────────────────────────────────────────────

JUNK_DATES = {pd.Timestamp("1899-12-30"), pd.Timestamp("1900-01-01"),
              pd.Timestamp("1900-01-02")}

def clean_ts(ts):
    """Return None if ts is a Delphi null-date sentinel or pre-2000."""
    if pd.isna(ts):
        return None
    t = pd.Timestamp(ts)
    if t in JUNK_DATES or t.year < 2000 or t.year > 2040:
        return None
    return t.tz_localize("UTC")

def rows_to_events(rows, case_id, activity, timestamp, resource=None):
    """Convert flat query rows to event-log rows."""
    events = []
    for row in rows:
        ts = clean_ts(row.get(timestamp))
        if ts is None:
            continue
        ev = {
            CASE_COL: str(row[case_id]),
            ACT_COL:  activity,
            TS_COL:   ts,
        }
        if resource and row.get(resource):
            ev["org:resource"] = str(row[resource])
        events.append(ev)
    return events

def pivot_to_events(rows, case_id, ts_activity_map, resource_col=None):
    """
    For tables where multiple date columns each represent a different activity.
    ts_activity_map = {column_name: activity_label, ...}
    """
    events = []
    for row in rows:
        cid = str(row[case_id])
        for col, label in ts_activity_map.items():
            ts = clean_ts(row.get(col))
            if ts is None:
                continue
            ev = {CASE_COL: cid, ACT_COL: label, TS_COL: ts}
            if resource_col and row.get(resource_col):
                ev["org:resource"] = str(row[resource_col])
            events.append(ev)
    return events

def to_df(events):
    df = pd.DataFrame(events)
    if df.empty:
        return df
    df = df.sort_values(TS_COL)
    df[CASE_COL] = df[CASE_COL].astype(str)
    return df

def mine_and_save(df, name, slug, dependency_threshold=0.5):
    print(f"\n{'='*60}")
    print(f"Process: {name}")
    print(f"  Cases : {df[CASE_COL].nunique()}")
    print(f"  Events: {len(df)}")
    print(f"  Activities: {sorted(df[ACT_COL].unique())}")

    if df[CASE_COL].nunique() < 5:
        print(f"  SKIP — too few cases for meaningful mining")
        return

    # filter out cases with only 1 event (no edges in DFG)
    counts = df.groupby(CASE_COL)[ACT_COL].count()
    df = df[df[CASE_COL].isin(counts[counts > 1].index)].copy()
    print(f"  Cases after single-event filter: {df[CASE_COL].nunique()}")

    if df[CASE_COL].nunique() < 5:
        print(f"  SKIP — too few multi-event cases")
        return

    heu_net = pm4py.discover_heuristics_net(
        df,
        activity_key=ACT_COL,
        case_id_key=CASE_COL,
        timestamp_key=TS_COL,
        dependency_threshold=dependency_threshold,
        min_act_count=2,
        min_dfg_occurrences=2,
    )
    out_path = os.path.join(OUT_DIR, f"{slug}.png")
    pm4py.save_vis_heuristics_net(heu_net, out_path)
    print(f"  Saved → {out_path}")


def query(conn, sql):
    cur = conn.cursor()
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


# ── main ─────────────────────────────────────────────────────────────────────

def main():
    conn = psycopg2.connect(**DB)
    print("Connected to client_a_db")

    # ── 1. AR Invoice Lifecycle ───────────────────────────────────────────────
    rows = query(conn, """
        SELECT rnummer, datum, buchungsda, faellig, lastpaydate,
               fibuuebertragen, mahnstufe, lmahndatum, sachbearbeiter
        FROM t_rechnung
        WHERE datum IS NOT NULL AND datum > '2017-01-01'
    """)
    events = []
    for r in rows:
        cid = str(r["rnummer"])
        for col, label in [
            ("datum",       "Invoice Created"),
            ("buchungsda",  "Invoice Booked"),
            ("faellig",     "Payment Due"),
            ("lastpaydate", "Payment Received"),
        ]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                                "org:resource": str(r.get("sachbearbeiter") or "")})
        # FIBU transfer is a state flag, not a separate date — mark it at buchungsda
        if r.get("fibuuebertragen") == "T":
            ts = clean_ts(r.get("buchungsda"))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: "Sent to Accounting", TS_COL: ts})
        # Dunning (mahnstufe > 0 means reminder was sent)
        if r.get("mahnstufe") and int(r["mahnstufe"]) > 0:
            ts = clean_ts(r.get("lmahndatum"))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: f"Dunning L{r['mahnstufe']}", TS_COL: ts})

    mine_and_save(to_df(events), "AR Invoice Lifecycle", "01_ar_invoice_lifecycle")

    # ── 2. Project Delivery / Execution ──────────────────────────────────────
    # Case: objektnr — stitched from dokumente, lohnvorgang, rechnung
    events = []

    # Document events
    rows = query(conn, """
        SELECT objektnr, datum, druckdatum, ausfuehrung, mitarbeiter
        FROM t_dokumente
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """)
    for r in rows:
        cid = r["objektnr"]
        for col, label in [("datum", "Document Created"),
                            ("druckdatum", "Document Printed"),
                            ("ausfuehrung", "Execution Date Set")]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                                "org:resource": str(r.get("mitarbeiter") or "")})

    # Labor events
    rows = query(conn, """
        SELECT objektnr, datum, baustart, bauende, mitarbeiter
        FROM t_lohnvorgang
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """)
    for r in rows:
        cid = r["objektnr"]
        for col, label in [("baustart", "Work Started on Site"),
                            ("bauende",  "Work Completed on Site")]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                                "org:resource": str(r.get("mitarbeiter") or "")})

    # Invoice events
    rows = query(conn, """
        SELECT objektnr, datum, lastpaydate
        FROM t_rechnung
        WHERE objektnr IS NOT NULL AND objektnr != ''
          AND datum > '2020-01-01' AND datum < '2027-01-01'
    """)
    for r in rows:
        cid = r["objektnr"]
        for col, label in [("datum",       "Invoice Raised"),
                            ("lastpaydate", "Invoice Paid")]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts})

    mine_and_save(to_df(events), "Project Delivery / Execution", "02_project_delivery",
                  dependency_threshold=0.3)

    # ── 3. Quote-to-Order Conversion ─────────────────────────────────────────
    # datei=4 docs as cases; check if they resolve to an invoice
    rows = query(conn, """
        SELECT d.dokumentnr, d.kundennr, d.objektnr, d.datum,
               d.druckdatum, d.ausfuehrung, d.mitarbeiter
        FROM t_dokumente d
        WHERE d.datei = 4
          AND d.datum > '2020-01-01' AND d.datum < '2027-01-01'
    """)
    # Build set of (kundennr, objektnr) that have invoices
    invoice_combos = set()
    inv_dates = {}
    inv_rows = query(conn, """
        SELECT kundennr, objektnr, MIN(datum) as inv_date
        FROM t_rechnung
        WHERE datum > '2018-01-01'
        GROUP BY kundennr, objektnr
    """)
    for ir in inv_rows:
        key = (ir["kundennr"], ir["objektnr"])
        invoice_combos.add(key)
        inv_dates[key] = ir["inv_date"]

    events = []
    for r in rows:
        cid = str(r["dokumentnr"])
        key = (r["kundennr"], r["objektnr"])
        for col, label in [("datum",       "Quote Created"),
                            ("druckdatum",  "Quote Sent to Customer"),
                            ("ausfuehrung", "Execution Planned")]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                                "org:resource": str(r.get("mitarbeiter") or "")})
        if key in invoice_combos:
            ts = clean_ts(inv_dates[key])
            if ts:
                events.append({CASE_COL: cid, ACT_COL: "Order Won — Invoice Raised", TS_COL: ts})
        else:
            # Quote exists but no invoice → mark as unconverted
            ts = clean_ts(r.get("datum"))
            if ts:
                # shift slightly so it's a distinct event after creation
                events.append({CASE_COL: cid, ACT_COL: "Quote Not Converted",
                                TS_COL: ts + pd.Timedelta(days=1)})

    mine_and_save(to_df(events), "Quote-to-Order Conversion", "03_quote_to_order",
                  dependency_threshold=0.4)

    # ── 4. Supplier Payment (AP Lifecycle) ────────────────────────────────────
    rows = query(conn, """
        SELECT ilfdnr, liefernr, rnummer, betrag, typ,
               eingangsdatum, faellig, zahldatum
        FROM t_verbindl
        WHERE eingangsdatum IS NOT NULL
          AND eingangsdatum > '2020-01-01' AND eingangsdatum < '2027-01-01'
    """)
    events = []
    for r in rows:
        cid = str(r["ilfdnr"])
        for col, label in [
            ("eingangsdatum", "Supplier Invoice Received"),
            ("faellig",       "Payment Due"),
            ("zahldatum",     "Invoice Paid"),
        ]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                                "org:resource": str(r.get("liefernr") or "")})
        # If still open (no zahldatum), add an Open state after due date
        if not clean_ts(r.get("zahldatum")):
            ts = clean_ts(r.get("faellig"))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: "Invoice Still Open",
                                TS_COL: ts + pd.Timedelta(days=1)})

    mine_and_save(to_df(events), "Supplier Payment (AP Lifecycle)", "04_supplier_payment")

    # ── 5. Staged Billing (Abschlag → Schlussrechnung) ────────────────────────
    # Case: kundennr + '-' + objektnr; events = each invoice in sequence
    rows = query(conn, """
        SELECT kundennr, objektnr, typ, datum, lastpaydate, betrag, rnummer
        FROM t_rechnung
        WHERE typ IN ('A','S','R','X')
          AND datum > '2017-01-01' AND datum < '2027-01-01'
          AND objektnr IS NOT NULL AND objektnr != ''
        ORDER BY kundennr, objektnr, datum
    """)
    TYPE_LABEL = {
        "A": "Advance Invoice (Abschlag)",
        "S": "Final Invoice (Schlussrechnung)",
        "R": "Regular Invoice",
        "X": "Credit Note (Gutschrift)",
    }
    events = []
    for r in rows:
        cid = f"{r['kundennr']}-{r['objektnr']}"
        for col, label in [
            ("datum",       TYPE_LABEL.get(r["typ"], "Invoice")),
            ("lastpaydate", "Payment Received"),
        ]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts})

    mine_and_save(to_df(events), "Staged Billing", "05_staged_billing",
                  dependency_threshold=0.3)

    # ── 6. Workforce Time Tracking ────────────────────────────────────────────
    # Case: mitarbeiter (employee ID); events = each day's work lifecycle
    # Per day: Planned → Work Started → Work Completed
    # Enrich with planning data
    plan_rows = query(conn, """
        SELECT mitarbeiter, datum, enddatum
        FROM t_planung2
        WHERE datum > '2024-01-01' AND datum < '2027-01-01'
          AND mitarbeiter IS NOT NULL
    """)
    labor_rows = query(conn, """
        SELECT mitarbeiter, datum, baustart, bauende, kundennr, lohnstunden
        FROM t_lohnvorgang
        WHERE datum > '2024-01-01' AND datum < '2027-01-01'
          AND mitarbeiter IS NOT NULL
          AND kundennr NOT IN ('Urlaub', 'Krank', 'Kurzarbeit', 'Elternzeit', 'Feiertag')
    """)

    # Build plan lookup: (mitarbeiter, date) → planned
    planned = set()
    for r in plan_rows:
        ts = clean_ts(r.get("datum"))
        if ts:
            planned.add((str(r["mitarbeiter"]), ts.date()))

    events = []
    for r in labor_rows:
        emp = str(r["mitarbeiter"])
        ts_datum = clean_ts(r.get("datum"))
        if not ts_datum:
            continue
        cid = f"emp{emp}"

        # Was this day scheduled in planning?
        if (emp, ts_datum.date()) in planned:
            events.append({CASE_COL: cid, ACT_COL: "Work Scheduled",
                           TS_COL: ts_datum - pd.Timedelta(hours=1),
                           "org:resource": emp})

        for col, label in [("baustart", "Work Started"),
                            ("bauende",  "Work Completed")]:
            ts = clean_ts(r.get(col))
            if ts:
                events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                                "org:resource": emp})

        # Hours logged is always a closing event
        events.append({CASE_COL: cid, ACT_COL: "Hours Logged",
                       TS_COL: ts_datum + pd.Timedelta(hours=23),
                       "org:resource": emp})

    mine_and_save(to_df(events), "Workforce Time Tracking", "06_workforce_time",
                  dependency_threshold=0.3)

    # ── 7. Procurement (Goods Receipt) ────────────────────────────────────────
    # Case: artikelnr — track each material's receipt and then supplier invoice
    rows = query(conn, """
        SELECT lv.artikelnr, lv.datum AS receipt_date, lv.menge, lv.art,
               lv.liefernr, lv.kundennr, lv.objektnr,
               lv.bestellt, lv.bestellmenge
        FROM t_lagervorgang lv
        WHERE lv.datum > '2020-01-01' AND lv.datum < '2027-01-01'
          AND lv.artikelnr IS NOT NULL AND lv.artikelnr != ''
    """)

    # Supplier invoice dates per liefernr (for enrichment)
    supp_dates = {}
    srows = query(conn, """
        SELECT liefernr, MIN(eingangsdatum) as inv_date, MIN(zahldatum) as pay_date
        FROM t_verbindl
        WHERE eingangsdatum > '2020-01-01'
        GROUP BY liefernr
    """)
    for s in srows:
        supp_dates[s["liefernr"]] = s

    events = []
    ART_LABEL = {"R": "Goods Received", "0": "Stock Adjustment",
                 "1": "Stock Transfer", "4": "Return to Supplier",
                 "8": "Inventory Count", "9": "Write-off"}
    for r in rows:
        cid = str(r["artikelnr"])
        ts = clean_ts(r.get("receipt_date"))
        if not ts:
            continue
        label = ART_LABEL.get(str(r.get("art") or ""), "Movement")
        events.append({CASE_COL: cid, ACT_COL: label, TS_COL: ts,
                       "org:resource": str(r.get("liefernr") or "")})

        # If we ordered (bestellt qty > 0) add an "Order Placed" before receipt
        try:
            if r.get("bestellt") and float(r["bestellt"]) > 0:
                events.append({CASE_COL: cid, ACT_COL: "Order Placed",
                                TS_COL: ts - pd.Timedelta(days=1)})
        except (TypeError, ValueError):
            pass

        # Enrich with supplier invoice/payment if available
        sup = supp_dates.get(r.get("liefernr"))
        if sup:
            for col, label2 in [("inv_date", "Supplier Invoice Received"),
                                 ("pay_date", "Supplier Paid")]:
                ts2 = clean_ts(sup.get(col))
                if ts2:
                    events.append({CASE_COL: cid, ACT_COL: label2, TS_COL: ts2})

    mine_and_save(to_df(events), "Procurement (Goods Receipt)", "07_procurement",
                  dependency_threshold=0.3)

    conn.close()
    print(f"\n{'='*60}")
    print(f"Done. PNGs saved to: {os.path.abspath(OUT_DIR)}")


if __name__ == "__main__":
    main()
