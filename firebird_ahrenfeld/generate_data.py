"""
Synthetic data generator for the Ahrenfeld Bauservice-shaped Firebird database.

Populates the schema in schema.sql with a coherent, fully-synthetic dataset
(fake company/customer names, fabricated dates/amounts) sized to give
server_fastapi/app/pm/pm_handcrafted_client_b.py (process mining) and
Sven_ssbi/self-service-bi/ssbi_ahrenfeld/backend (Self-Service BI) enough
data to produce meaningful results, without copying any real business data.

Usage: python generate_data.py   (reads FB_* env vars, see bottom of file)
"""
from __future__ import annotations

import os
import random
import time
from datetime import datetime, timedelta, date, time as dt_time
from pathlib import Path

import firebird.driver

try:
    from faker import Faker
    fake = Faker("de_DE")
except ImportError:
    fake = None


def _company_name() -> str:
    if fake:
        return fake.company()
    return f"Muster GmbH {random.randint(1000, 9999)}"


def _person_name() -> str:
    if fake:
        return fake.name()
    return f"Mitarbeiter {random.randint(1, 999)}"


def _street() -> str:
    if fake:
        return fake.street_address()
    return f"Musterstraße {random.randint(1, 200)}"


RNG = random.Random(42)  # deterministic so re-runs produce the same demo data


def _rand_date(start: date, end: date) -> datetime:
    delta_days = (end - start).days
    d = start + timedelta(days=RNG.randint(0, max(delta_days, 0)))
    return datetime.combine(d, dt_time(RNG.randint(6, 17), RNG.choice([0, 15, 30, 45])))


def _maybe(prob: float) -> bool:
    return RNG.random() < prob


# ─── Reference data ────────────────────────────────────────────────────────

COUNTRIES = [
    (1, "DEU", "Deutschland"), (2, "FRA", "Frankreich"), (3, "CHE", "Schweiz"),
    (4, "AUT", "Österreich"), (5, "NLD", "Niederlande"),
]
ZIP_CITIES = [
    ("77652", "Offenburg"), ("77694", "Kehl"), ("77704", "Oberkirch"),
    ("77716", "Haslach"), ("77855", "Achern"), ("79098", "Freiburg"),
    ("76133", "Karlsruhe"), ("70173", "Stuttgart"), ("79761", "Waldshut-Tiengen"),
    ("77933", "Lahr"), ("78050", "Villingen-Schwenningen"), ("79539", "Lörrach"),
]
ORDER_STATUS = [
    (1, "Angelegt"), (2, "Bestätigt"), (3, "In Ausführung"),
    (4, "Abgeschlossen"), (5, "Archiviert"), (6, "Storniert"),
]
ORDER_TYPES = [
    (1, "Neubau"), (2, "Sanierung"), (3, "Wartung"), (4, "Reparatur"), (5, "Beratung"),
]
PROJECT_STATUS = [(1, "Geplant"), (2, "Aktiv"), (3, "Abgeschlossen"), (4, "Pausiert")]
INVOICE_TYPES = [(1, "Abschlagsrechnung"), (2, "Schlussrechnung"), (3, "Rechnung"), (4, "Gutschrift")]
REMINDER_DEFS = [(1, 1, "Zahlungserinnerung"), (2, 2, "1. Mahnung"), (3, 3, "2. Mahnung")]
COST_CENTERS = [
    (1, "4000 Material"), (2, "4100 Lohn"), (3, "4200 Fremdleistung"),
    (4, "4300 Fahrzeuge"), (5, "4400 Geräte"), (6, "4500 Werkzeug"),
    (7, "4600 Verwaltung"), (8, "4710 Sonstiges"),
]
ACTIVITIES = [
    (1, "Montage"), (2, "Wartung"), (3, "Reparatur"), (4, "Beratung"),
    (5, "Fahrzeit"), (6, "Aufmaß"), (7, "Dokumentation"),
]
DOCUMENT_GROUPS = [(1, "Auftragsbestätigung"), (2, "Fotodokumentation"), (3, "Prüfprotokoll")]
MATERIAL_TYPES = [(1, "Rohre & Fittinge"), (2, "Elektromaterial"), (3, "Sanitär"), (4, "Werkzeug"), (5, "Dämmstoffe")]
MATERIAL_GROUPS = [
    (1, "PVC-Rohre", 1), (2, "Kupferfittinge", 1), (3, "Kabel", 2), (4, "Schalter", 2),
    (5, "Armaturen", 3), (6, "Sanitärkeramik", 3), (7, "Handwerkzeug", 4),
    (8, "Elektrowerkzeug", 4), (9, "Mineralwolle", 5),
]
MATERIAL_NAMES = [
    "Kupferrohr 15mm", "Kupferrohr 22mm", "PVC-Rohr DN100", "Winkelfitting 90°",
    "T-Stück 22mm", "NYM-Kabel 3x1.5", "NYM-Kabel 5x2.5", "Lichtschalter UP",
    "Steckdose UP", "Mischbatterie Bad", "WC-Keramik", "Waschbecken",
    "Hammer", "Rohrzange", "Akkuschrauber", "Bohrhammer", "Mineralwolle 100mm",
]


def create_schema(cur) -> None:
    ddl_path = Path(__file__).parent / "schema.sql"
    statements = ddl_path.read_text(encoding="utf-8").split(";")
    for stmt in statements:
        stmt = stmt.strip()
        if stmt:
            cur.execute(stmt)


def seed_reference_data(cur) -> None:
    for row in COUNTRIES:
        cur.execute("INSERT INTO ADRCOUNTRIES (ACO_ID, ACO_ISO3166_A3, ACO_SHORTNAME) VALUES (?, ?, ?)", row)
    for i, (zip_, city) in enumerate(ZIP_CITIES, start=1):
        cur.execute("INSERT INTO ADRZIP (AZP_ID, AZP_ZIP, AZP_CITY) VALUES (?, ?, ?)", (i, zip_, city))
    for row in ORDER_STATUS:
        cur.execute("INSERT INTO ORDERSTATUS (ORS_ID, ORS_NAME) VALUES (?, ?)", row)
    for row in ORDER_TYPES:
        cur.execute("INSERT INTO ORDERTYPES (ORT_ID, ORT_DISPLAYNAME) VALUES (?, ?)", row)
    for row in PROJECT_STATUS:
        cur.execute("INSERT INTO PROJECTSTATUS (PRS_ID, PRS_NAME) VALUES (?, ?)", row)
    for row in INVOICE_TYPES:
        cur.execute("INSERT INTO CUSTOMERINVOICETYPES (CIT_ID, CIT_NAME) VALUES (?, ?)", row)
    for row in REMINDER_DEFS:
        cur.execute("INSERT INTO REMINDERDEF (REM_ID, REM_SEQUENCE, REM_NAME) VALUES (?, ?, ?)", row)
    for row in COST_CENTERS:
        cur.execute("INSERT INTO COSTCENTER (COC_ID, COC_NAME) VALUES (?, ?)", row)
    for row in ACTIVITIES:
        cur.execute("INSERT INTO ACTIVITIES (AVT_ID, AVT_NAME) VALUES (?, ?)", row)
    for row in DOCUMENT_GROUPS:
        cur.execute("INSERT INTO DOCUMENTGROUPS (DGS_ID, DGS_NAME) VALUES (?, ?)", row)
    for row in MATERIAL_TYPES:
        cur.execute("INSERT INTO MATERIALTYPE (MTY_ID, MTY_NAME) VALUES (?, ?)", row)
    for row in MATERIAL_GROUPS:
        cur.execute("INSERT INTO MATGROUP (MGR_ID, MGR_NAME, MGR_MTY_ID) VALUES (?, ?, ?)", row)


def seed_customers(cur, n: int = 200) -> list[int]:
    ada_id = 1
    customer_ids = []
    for cus_id in range(1, n + 1):
        zip_row = RNG.choice(ZIP_CITIES)
        azp_id = ZIP_CITIES.index(zip_row) + 1
        aco_id = 1 if RNG.random() < 0.9 else RNG.choice([2, 3, 4, 5])
        cur.execute(
            "INSERT INTO ADDRESSDATA (ADA_ID, ADA_NAME1, ADA_AZP_ID, ADA_ACO_ID) VALUES (?, ?, ?, ?)",
            (ada_id, _company_name(), azp_id, aco_id),
        )
        cur.execute(
            "INSERT INTO CUSTOMER (CUS_ID, CUS_NR, CUS_ADA_ID) VALUES (?, ?, ?)",
            (cus_id, f"K-{10000 + cus_id}", ada_id),
        )
        customer_ids.append(cus_id)
        ada_id += 1
    return customer_ids


def seed_projects(cur, customer_ids: list[int], n: int = 150) -> list[int]:
    project_ids = []
    for prj_id in range(1, n + 1):
        cus_id = RNG.choice(customer_ids)
        created = _rand_date(date(2018, 1, 1), date(2026, 6, 1))
        prs_id = RNG.choice(PROJECT_STATUS)[0]
        cur.execute(
            "INSERT INTO PROJECTSROOT (PRJ_ID, PRJ_NR, PRJ_NAME, PRJ_CUS_ID, PRJ_PRS_ID, PRJ_CREATIONDATE) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (prj_id, f"P-{2000 + prj_id}", f"Projekt {fake.catch_phrase() if fake else prj_id}", cus_id, prs_id, created),
        )
        project_ids.append(prj_id)
    return project_ids


def seed_orders(cur, customer_ids: list[int], project_ids: list[int], n: int = 600):
    """Returns (order_ids, order_meta) where order_meta[ord_id] = (created, cus_id)."""
    order_ids = []
    order_meta = {}
    ocl_id = 1
    orc_id = 1
    for ord_id in range(1, n + 1):
        cus_id = RNG.choice(customer_ids)
        prj_id = RNG.choice(project_ids) if _maybe(0.7) else None
        created = _rand_date(date(2018, 1, 1), date(2026, 6, 1))

        # Realistic order status lifecycle: walk through a subset of states in order.
        # Compute the full changelog trail *before* inserting anything, so the
        # ORDERS row (which ORDERSCHANGELOG.OCL_ORD_ID FK-references) exists first.
        lifecycle = [1, 2, 3, 4, 5]
        if _maybe(0.05):
            lifecycle = [1, 6]  # cancelled early
        cur_ts = created
        prev_status = None
        final_status = lifecycle[0]
        changelog_rows = []
        for step_status in lifecycle:
            cur_ts = cur_ts + timedelta(days=RNG.randint(2, 45))
            if prev_status is not None:
                changelog_rows.append((cur_ts, prev_status, step_status, None, None))
            prev_status = step_status
            final_status = step_status
        # Occasionally also log a type change (independent of status walk)
        if _maybe(0.15):
            old_t, new_t = RNG.sample([t[0] for t in ORDER_TYPES], 2)
            changelog_rows.append((created + timedelta(days=RNG.randint(1, 20)), None, None, old_t, new_t))

        archiving = cur_ts if final_status == 5 else None
        invoicedate = created + timedelta(days=RNG.randint(10, 60)) if final_status in (4, 5) else None
        ad_date = created + timedelta(days=RNG.randint(5, 15))

        cur.execute(
            "INSERT INTO ORDERS (ORD_ID, ORD_NR, ORD_NAME, ORD_CUS_ID, ORD_PRJ_ID, ORD_ORS_ID, "
            "ORD_CREATIONDATE, ORD_ARCHIVINGDATE, ORD_AD_DATE, ORD_INVOICEDATE, ORD_ORDERVALUE, ORD_INVOICEDVALUE) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ord_id, f"A-{5000 + ord_id}", f"Auftrag {fake.bs() if fake else ord_id}", cus_id, prj_id, final_status,
             created, archiving, ad_date, invoicedate, None, None),
        )
        order_ids.append(ord_id)
        order_meta[ord_id] = {"created": created, "cus_id": cus_id, "final_status": final_status}

        for ts, old_s, new_s, old_t, new_t in changelog_rows:
            cur.execute(
                "INSERT INTO ORDERSCHANGELOG "
                "(OCL_ID, OCL_ORD_ID, OCL_TIMESTAMP, OCL_ORS_ID_OLD, OCL_ORS_ID_NEW, OCL_ORT_ID_OLD, OCL_ORT_ID_NEW) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ocl_id, ord_id, ts, old_s, new_s, old_t, new_t),
            )
            ocl_id += 1

        # 1-2 order-calculation snapshots per order (money lives here, not on ORDERS)
        gross = round(RNG.uniform(800, 45000), 2)
        net = round(gross / 1.19, 2)
        cost = round(net * RNG.uniform(0.5, 0.85), 2)
        for snap_offset in ([0] if _maybe(0.6) else [0, 30]):
            cur.execute(
                "INSERT INTO ORDERCALCULATIONS (ORC_ID, ORC_ORD_ID, ORC_DATE, ORC_SUM_CUSTOMERINVOICE_GROSS, "
                "ORC_SUM_CUSTOMERINVOICE, ORC_POST_COSTTOTAL) VALUES (?, ?, ?, ?, ?, ?)",
                (orc_id, ord_id, created + timedelta(days=snap_offset), gross, net, cost),
            )
            orc_id += 1
    return order_ids, order_meta


def seed_customer_invoices(cur, order_ids: list[int], order_meta: dict, n_target: int = 800):
    cin_id = 1
    cip_id = 1
    cpa_id = 1
    cri_id = 1
    invoice_orders = RNG.choices(order_ids, k=n_target)
    for ord_id in invoice_orders:
        meta = order_meta[ord_id]
        created = meta["created"] + timedelta(days=RNG.randint(5, 40))
        invoicedate = created + timedelta(days=RNG.randint(0, 3))
        ad_date = invoicedate + timedelta(days=14)   # payment due
        ad_date2 = invoicedate + timedelta(days=30)  # final due
        cd1 = invoicedate + timedelta(days=7)
        cd2 = invoicedate + timedelta(days=14)
        cd3 = invoicedate + timedelta(days=21)
        valuta = ad_date

        gross = round(RNG.uniform(400, 28000), 2)
        net = round(gross / 1.19, 2)
        is_cancelled = "Y" if _maybe(0.02) else "N"
        not_for_acc = "Y" if _maybe(0.01) else "N"

        # Payment behaviour: 70% paid on time, 15% paid late, 15% still open
        outcome = RNG.random()
        paid_date = None
        payed_amount = 0.0
        closed = None
        if is_cancelled == "N":
            if outcome < 0.70:
                paid_date = valuta - timedelta(days=RNG.randint(0, 10))
                payed_amount = gross
                closed = paid_date + timedelta(days=1)
            elif outcome < 0.85:
                paid_date = valuta + timedelta(days=RNG.randint(5, 90))
                payed_amount = gross
                closed = paid_date + timedelta(days=1)
            # else: stays open, payed_amount 0

        outstanding = round(gross - payed_amount, 2)

        cur.execute(
            "INSERT INTO CUSTOMERINVOICE (CIN_ID, CIN_CIT_ID, CIN_CREATED, CIN_INVOICEDATE, CIN_AD_DATE, "
            "CIN_AD_DATE2, CIN_CASHDISCOUNTDATE1, CIN_CASHDISCOUNTDATE2, CIN_CASHDISCOUNTDATE3, CIN_VALUTADATE, "
            "CIN_DATEOFPAYMENT, CIN_CLOSEDATE, CIN_GROSSPRICE, CIN_NETAMOUNT, CIN_PAYEDAMOUNT, CIN_OUTSTANDINGAMOUNT, "
            "CIN_ISCANCELLED, CIN_NOTFORACCOUNTING, CIN_CINOTFORACCOUNTING) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cin_id, RNG.choice(INVOICE_TYPES)[0], created, invoicedate, ad_date, ad_date2, cd1, cd2, cd3,
             valuta, paid_date, closed, gross, net, payed_amount, outstanding, is_cancelled, not_for_acc, "N"),
        )
        cur.execute(
            "INSERT INTO CUSTOMERINVOICEPOS (CIP_ID, CIP_ORD_ID, CIP_CIN_ID) VALUES (?, ?, ?)",
            (cip_id, ord_id, cin_id),
        )
        cip_id += 1

        if paid_date:
            cur.execute(
                "INSERT INTO CUSTOMERPAYMENTS (CPA_ID, CPA_CIN_ID, CPA_DATE) VALUES (?, ?, ?)",
                (cpa_id, cin_id, paid_date),
            )
            cpa_id += 1
        elif outstanding > 0 and _maybe(0.5):
            # Overdue and unpaid: generate a dunning trail
            for level, (rem_id, seq, _name) in enumerate(REMINDER_DEFS):
                if _maybe(0.7 - level * 0.2):
                    cur.execute(
                        "INSERT INTO CUST_INV_REMINDS (CRI_ID, CRI_CIN_ID, CRI_DATE, CRI_REM_ID) VALUES (?, ?, ?, ?)",
                        (cri_id, cin_id, ad_date2 + timedelta(days=14 * (level + 1)), rem_id),
                    )
                    cri_id += 1
        cin_id += 1


def seed_procurement(cur, n_orderings: int = 500):
    ons_id = 1
    sin_id = 1
    spa_id = 1
    str_id = 1
    sip_id = 1
    ons_nrs = []
    for i in range(1, n_orderings + 1):
        created = _rand_date(date(2018, 1, 1), date(2026, 6, 1))
        quotation = created + timedelta(days=RNG.randint(1, 5))
        req = created + timedelta(days=RNG.randint(7, 21))
        giv = req + timedelta(days=RNG.randint(-2, 5))
        actual = giv + timedelta(days=RNG.randint(0, 10)) if _maybe(0.85) else None
        ons_nr = f"ONS-{9000 + i}"
        cur.execute(
            "INSERT INTO ORDERINGS (ONS_ID, ONS_NR, ONS_SUP_ID, ONS_CREATIONDATE, ONS_QUOTATIONDATE, "
            "ONS_DELIVERYDATEREQ, ONS_DELIVERYDATEGIV, ONS_DELIVERYDATE) VALUES (?,?,?,?,?,?,?,?)",
            (ons_id, ons_nr, None, created, quotation, req, giv, actual),
        )
        ons_nrs.append((ons_id, ons_nr))
        if actual:
            cur.execute(
                "INSERT INTO STOCKTRACKING (STR_ID, STR_ONS_ID, STR_DATE) VALUES (?, ?, ?)",
                (str_id, ons_id, actual),
            )
            str_id += 1
        ons_id += 1

    # ~45% of supplier invoices reference a real ONS_NR (text join, not FK) — mirrors real sparsity
    for i in range(1, int(n_orderings * 1.0) + 1):
        inbox = _rand_date(date(2018, 1, 1), date(2026, 6, 1))
        invoicedate = inbox + timedelta(days=RNG.randint(0, 3))
        ad_date = invoicedate + timedelta(days=21)
        ad_date2 = invoicedate + timedelta(days=45)
        cd1, cd2, cd3 = (invoicedate + timedelta(days=d) for d in (10, 20, 30))
        gross = round(RNG.uniform(200, 15000), 2)
        matched_nr = RNG.choice(ons_nrs)[1] if _maybe(0.45) else None
        paid = _maybe(0.75)
        payed_amount = gross if paid else round(gross * RNG.uniform(0, 0.5), 2)
        outstanding = round(gross - payed_amount, 2)

        cur.execute(
            "INSERT INTO SUPPLIERINVOICE (SIN_ID, SIN_ORDER_ONS_NR, SIN_INBOXDATE, SIN_INVOICEDATE, SIN_AD_DATE, "
            "SIN_AD_DATE2, SIN_CASHDISCOUNTDATE1, SIN_CASHDISCOUNTDATE2, SIN_CASHDISCOUNTDATE3, SIN_VALUTADATE, "
            "SIN_GROSSPRICE, SIN_PAYEDAMOUNT, SIN_OUTSTANDINGAMOUNT, SIN_ISCANCELLED, SIN_NOTFORACCOUNTING) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sin_id, matched_nr, inbox, invoicedate, ad_date, ad_date2, cd1, cd2, cd3, ad_date,
             gross, payed_amount, outstanding, "N", "N"),
        )
        cur.execute(
            "INSERT INTO SUPPLIERINVOICEPOS (SIP_ID, SIP_SIN_ID, SIP_COC_ID) VALUES (?, ?, ?)",
            (sip_id, sin_id, RNG.choice(COST_CENTERS)[0]),
        )
        sip_id += 1
        if paid:
            cur.execute(
                "INSERT INTO SUPPLIERPAYMENTS (SPA_ID, SPA_SIN_ID, SPA_DATE) VALUES (?, ?, ?)",
                (spa_id, sin_id, ad_date + timedelta(days=RNG.randint(-5, 15))),
            )
            spa_id += 1
        sin_id += 1


def seed_workforce(cur, n_employees: int = 30):
    tem_id = 1
    tir_id = 1
    ccr_id_start = 1
    spl_id = 1
    sps_id = 1

    start_date = date(2020, 1, 1)
    end_date = date(2026, 6, 1)
    n_weeks = (end_date - start_date).days // 7

    for week in range(n_weeks):
        week_start = start_date + timedelta(weeks=week)
        year, kw, _ = week_start.isocalendar()
        spl_id_this_week = spl_id
        cur.execute(
            "INSERT INTO STAFFPLANNING (SPL_ID, SPL_NAME, SPL_YEAR, SPL_KW, SPL_CONTINGENTSUM) VALUES (?,?,?,?,?)",
            (spl_id, f"KW{kw}/{year}", year, kw, round(n_employees * 40.0, 2)),
        )
        spl_id += 1
        for emp_id in range(1, n_employees + 1):
            if _maybe(0.1):
                continue  # absence week
            h1 = round(RNG.uniform(30, 42), 2)
            h2 = round(RNG.uniform(0, 6), 2)
            cur.execute(
                "INSERT INTO STAFFPLANNINGRESULTS (SPS_ID, SPS_SPL_ID, SPS_EMP_ID, SPS_HOURS1, SPS_HOURS2) "
                "VALUES (?,?,?,?,?)",
                (sps_id, spl_id_this_week, emp_id, h1, h2),
            )
            sps_id += 1
            for day_offset in range(5):
                if _maybe(0.05):
                    continue
                work_date = week_start + timedelta(days=day_offset)
                if work_date > end_date:
                    continue
                cur.execute(
                    "INSERT INTO TIMEEMPLOYEE (TEM_ID, TEM_EMP_ID, TEM_DATE) VALUES (?, ?, ?)",
                    (tem_id, emp_id, work_date),
                )
                from_h = RNG.choice([7, 8])
                from_t = dt_time(from_h, 0)
                to_t = dt_time(min(from_h + RNG.randint(6, 9), 20), RNG.choice([0, 30]))
                labour_cost = round(RNG.uniform(180, 320), 2)
                cur.execute(
                    "INSERT INTO TIMERECORDS (TIR_ID, TIR_TEM_ID, TIR_AVT_ID, TIR_COC_ID, TIR_FROM_TIME, "
                    "TIR_TO_TIME, TIR_CREATED, TIR_LABOURCOSTS) VALUES (?,?,?,?,?,?,?,?)",
                    (tir_id, tem_id, RNG.choice(ACTIVITIES)[0], RNG.choice(COST_CENTERS)[0],
                     from_t, to_t, datetime.combine(work_date, to_t), labour_cost),
                )
                tir_id += 1
                tem_id += 1

    # Attach a coarse labour-cost result per ORDERCALCULATIONS row
    cur.execute("SELECT ORC_ID FROM ORDERCALCULATIONS")
    orc_ids = [r[0] for r in cur.fetchall()]
    ccr_id = ccr_id_start
    for orc_id in orc_ids:
        if _maybe(0.6):
            cur.execute(
                "INSERT INTO COSTCENTERRESULTS (CCR_ID, CCR_ORC_ID, CCR_TIMECOST, CCR_POST_HOURS) VALUES (?,?,?,?)",
                (ccr_id, orc_id, round(RNG.uniform(500, 8000), 2), round(RNG.uniform(20, 200), 2)),
            )
            ccr_id += 1


def seed_field_and_delivery(cur, order_ids: list[int], order_meta: dict):
    doc_id = 1
    cnl_id = 1
    dno_id = 1
    dni_id = 1
    docs = []
    for dgs_id, _ in DOCUMENT_GROUPS:
        cur.execute("INSERT INTO DOCUMENTS (DOC_ID, DOC_DGS_ID) VALUES (?, ?)", (doc_id, dgs_id))
        docs.append(doc_id)
        doc_id += 1

    for ord_id in order_ids:
        meta = order_meta[ord_id]
        if meta["created"].year < 2022:
            continue  # CRAFTNOTELOG filtered to > 2022-01-01 by the PM consumer
        if _maybe(0.4):
            ts = meta["created"] + timedelta(days=RNG.randint(1, 60))
            cur.execute(
                "INSERT INTO CRAFTNOTELOG (CNL_ID, CNL_ORD_ID, CNL_DOC_ID, CNL_TIME, CNL_TIMES_OK, CNL_TIMES_SKIPPED) "
                "VALUES (?,?,?,?,?,?)",
                (cnl_id, ord_id, RNG.choice(docs), ts, RNG.randint(1, 8), RNG.randint(0, 2)),
            )
            cnl_id += 1

        if _maybe(0.3):
            dno_date = meta["created"] + timedelta(days=RNG.randint(5, 30))
            receipt = dno_date + timedelta(days=RNG.randint(0, 5))
            cur.execute(
                "INSERT INTO DELIVERYNOTES (DNO_ID, DNO_DATE, DNO_RECEIPTDATE) VALUES (?, ?, ?)",
                (dno_id, dno_date, receipt),
            )
            cur.execute(
                "INSERT INTO DELIVERYNOTEITEMS (DNI_ID, DNI_ORD_ID, DNI_DNO_ID) VALUES (?, ?, ?)",
                (dni_id, ord_id, dno_id),
            )
            dno_id += 1
            dni_id += 1


def seed_materials(cur):
    mat_id = 1
    mtu_id = 1
    mui_id = 1
    stm_id = 1
    mat_ids = []
    for i, name in enumerate(MATERIAL_NAMES, start=1):
        mgr_id, mty_id = RNG.choice([(g[0], g[2]) for g in MATERIAL_GROUPS])
        cur.execute(
            "INSERT INTO MATROOT (MAT_ID, MAT_NAME, MAT_MGR_ID, MAT_TYPE) VALUES (?, ?, ?, ?)",
            (mat_id, name, mgr_id, mty_id),
        )
        mat_ids.append(mat_id)
        cur.execute(
            "INSERT INTO STOCKMATERIAL (STM_ID, STM_MAT_ID, STM_STO_ID, STM_QUANTITY) VALUES (?, ?, ?, ?)",
            (stm_id, mat_id, RNG.randint(1, 3), round(RNG.uniform(0, 500), 3)),
        )
        stm_id += 1
        mat_id += 1

    cur.execute("SELECT ORC_ID FROM ORDERCALCULATIONS")
    orc_ids = [r[0] for r in cur.fetchall()]
    for orc_id in orc_ids:
        if not _maybe(0.5):
            continue
        mtu_date = _rand_date(date(2019, 1, 1), date(2026, 6, 1))
        cur.execute(
            "INSERT INTO MATERIALUSED (MTU_ID, MTU_DATE, MTU_SUM_COST, MTU_EMP_ID) VALUES (?, ?, ?, ?)",
            (mtu_id, mtu_date, round(RNG.uniform(100, 5000), 2), RNG.randint(1, 30)),
        )
        for _ in range(RNG.randint(1, 4)):
            qty = round(RNG.uniform(1, 50), 3)
            price = round(qty * RNG.uniform(2, 40), 2)
            cur.execute(
                "INSERT INTO MATERIALUSEDITEMS (MUI_ID, MUI_MTU_ID, MUI_MAT_ID, MUI_ORC_ID, MUI_TOTALPRICE, MUI_QUANTITY) "
                "VALUES (?,?,?,?,?,?)",
                (mui_id, mtu_id, RNG.choice(mat_ids), orc_id, price, qty),
            )
            mui_id += 1
        mtu_id += 1


def main():
    host = os.getenv("FB_HOST", "localhost")
    port = int(os.getenv("FB_PORT", "3050"))
    database = os.getenv("FB_DATABASE", "/firebird/data/ahrenfeld.fdb")
    user = os.getenv("FB_USER", "sysdba")
    password = os.getenv("FB_PASSWORD", "masterkey")

    dsn = f"{host}/{port}:{database}"
    print(f"Connecting to {dsn} ...")
    con = None
    last_exc = None
    for attempt in range(1, 16):
        try:
            con = firebird.driver.connect(dsn, user=user, password=password)
            break
        except Exception as exc:  # noqa: BLE001 - retry on any connect failure
            last_exc = exc
            print(f"Connect attempt {attempt}/15 failed: {exc}")
            time.sleep(4)
    if con is None:
        raise last_exc
    cur = con.cursor()

    # Idempotency: docker-compose may re-run this "restart: no" one-off job
    # (e.g. whenever a dependent service is recreated) against a database
    # that's already fully seeded. Firebird DDL isn't naturally idempotent
    # (no CREATE TABLE IF NOT EXISTS), so detect a prior run and exit early
    # rather than fail on "table already exists".
    try:
        cur.execute("SELECT 1 FROM RDB$RELATIONS WHERE RDB$RELATION_NAME = 'CUSTOMER'")
        already_seeded = cur.fetchone() is not None
    except Exception:
        already_seeded = False
    if already_seeded:
        print("Schema already exists — database was already seeded. Skipping.")
        cur.close()
        con.close()
        return

    print("Creating schema...")
    create_schema(cur)
    con.commit()

    print("Seeding reference data...")
    seed_reference_data(cur)
    con.commit()

    print("Seeding customers...")
    customer_ids = seed_customers(cur)
    con.commit()

    print("Seeding projects...")
    project_ids = seed_projects(cur, customer_ids)
    con.commit()

    print("Seeding orders + changelog + calculations...")
    order_ids, order_meta = seed_orders(cur, customer_ids, project_ids)
    con.commit()

    print("Seeding customer invoices + payments + dunning...")
    seed_customer_invoices(cur, order_ids, order_meta)
    con.commit()

    print("Seeding procurement (orderings + supplier invoices)...")
    seed_procurement(cur)
    con.commit()

    print("Seeding workforce (time tracking + staff planning) — this is the slow part...")
    seed_workforce(cur)
    con.commit()

    print("Seeding field notes + delivery notes...")
    seed_field_and_delivery(cur, order_ids, order_meta)
    con.commit()

    print("Seeding materials + stock...")
    seed_materials(cur)
    con.commit()

    cur.close()
    con.close()
    print("Done — Ahrenfeld Bauservice synthetic Firebird database populated.")


if __name__ == "__main__":
    main()
