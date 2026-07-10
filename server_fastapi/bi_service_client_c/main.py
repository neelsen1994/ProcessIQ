"""
Client C BI microservice.

Derives a RECHNUNG-shaped `rechnung` table from the MySQL `procmine` database
(modul_invoice_important + modul_invoice_paid_important + modul_project_important)
into an in-memory SQLite DB, and serves it exactly like the original, never-
committed `BI_Service_Falkner` (see instructions/KINCHI_LAPTOP_SETUP_GUIDE.md,
Appendix A) — a read-only /finance/sql endpoint plus a raw-rows endpoint.

This keeps the demo on a single source of truth (the MySQL `procmine` DB
loaded from data/Falkner/*.csv) while still satisfying the two existing
integration points that expect the original RECHNUNG.csv shape:
  - ki_frontend BICCFinanceTab.jsx  -> GET  /finance/raw
  - chat_v2.py's _client_c_dispatch -> POST /finance/sql (for SQL referencing
    the `rechnung` table)

MySQL stores amount/paid_amount/netto in CENTS; this service converts to EUR.
"""
from __future__ import annotations

import os
import re
import sqlite3
import time
from datetime import datetime
from typing import Optional

import mysql.connector
import pandas as pd
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

MYSQL_HOST = os.getenv("MYSQL_HOST", "mysql_server")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "YourPassword")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "procmine")

_SENTINEL_DATES = {"1111-11-11", "0000-00-00", "1899-12-30", "1900-01-01"}

app = FastAPI(title="Client C BI Service (procmine-derived rechnung view)")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_sqlite_conn: Optional[sqlite3.Connection] = None


def _clean_date(value) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s in _SENTINEL_DATES:
        return None
    return s


def _connect_mysql(retries: int = 10, delay_s: float = 3.0):
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            return mysql.connector.connect(
                host=MYSQL_HOST, port=MYSQL_PORT, user=MYSQL_USER,
                password=MYSQL_PASSWORD, database=MYSQL_DATABASE,
                connection_timeout=30,
            )
        except Exception as exc:  # noqa: BLE001 - retry on any connect failure
            last_exc = exc
            print(f"[bi_service_client_c] MySQL connect attempt {attempt}/{retries} failed: {exc}")
            time.sleep(delay_s)
    raise last_exc


def _load_rechnung_dataframe() -> pd.DataFrame:
    conn = _connect_mysql()
    try:
        invoices = pd.read_sql(
            """
            SELECT invoice_id, project_id, customer_id, invoice_date, duedate,
                   amount, paid_amount, netto, typ, projektbez1
            FROM modul_invoice_important
            """,
            conn,
        )
        payments = pd.read_sql(
            "SELECT invoice_id, paid_date, paid_amount FROM modul_invoice_paid_important",
            conn,
        )
        projects = pd.read_sql(
            "SELECT project_id, project_date FROM modul_project_important", conn
        )
    finally:
        conn.close()

    pay_agg = (
        payments.groupby("invoice_id")
        .agg(total_paid=("paid_amount", "sum"), last_paid_date=("paid_date", "max"))
        .reset_index()
    )
    df = invoices.merge(pay_agg, on="invoice_id", how="left")
    df = df.merge(projects, on="project_id", how="left")

    df["RNUMMER"] = df["invoice_id"].astype(str)
    df["KUNDENNR"] = df["customer_id"]
    df["invoice_date"] = df["invoice_date"].apply(_clean_date)
    df["project_date"] = df["project_date"].apply(_clean_date)
    df["BUCHUNGSDA"] = df["invoice_date"]
    df["BETRAG"] = (df["amount"].fillna(0) / 100.0).round(2)
    # Prefer the sum of actual payment rows; fall back to the invoice's own
    # paid_amount field (also in cents) if no payment rows exist.
    df["paid_amount"] = (
        df["total_paid"].fillna(df["paid_amount"].fillna(0)) / 100.0
    ).round(2)
    df["netto"] = (df["netto"].fillna(0) / 100.0).round(2)
    df["status"] = df.apply(
        lambda r: "PAID"
        if r["BETRAG"] and (r["paid_amount"] or 0) >= r["BETRAG"] * 0.99
        else "OPEN",
        axis=1,
    )

    def _delay(row) -> Optional[int]:
        due = _clean_date(row.get("duedate"))
        paid = _clean_date(row.get("last_paid_date"))
        if not due or not paid:
            return None
        try:
            d_due = datetime.strptime(due[:10], "%Y-%m-%d")
            d_paid = datetime.strptime(paid[:10], "%Y-%m-%d")
        except ValueError:
            return None
        return (d_due - d_paid).days

    df["difference_FAELLIG_LASTPAYDATE"] = df.apply(_delay, axis=1)

    def _parts(row):
        d = _clean_date(row.get("invoice_date"))
        if not d:
            return pd.Series([None, None, None])
        try:
            dt = datetime.strptime(d[:10], "%Y-%m-%d")
        except ValueError:
            return pd.Series([None, None, None])
        return pd.Series([dt.year, dt.month, (dt.month - 1) // 3 + 1])

    df[["year", "month", "quarter"]] = df.apply(_parts, axis=1)

    out_cols = [
        "RNUMMER", "project_id", "KUNDENNR", "invoice_date", "project_date",
        "BUCHUNGSDA", "BETRAG", "paid_amount", "netto", "typ", "projektbez1",
        "difference_FAELLIG_LASTPAYDATE", "status", "year", "month", "quarter",
    ]
    return df[out_cols]


@app.on_event("startup")
def _startup():
    global _sqlite_conn
    df = _load_rechnung_dataframe()
    _sqlite_conn = sqlite3.connect(":memory:", check_same_thread=False)
    df.to_sql("rechnung", _sqlite_conn, if_exists="replace", index=False)
    print(f"[bi_service_client_c] loaded {len(df)} rows into in-memory 'rechnung' table")


@app.get("/health")
def health():
    return {"status": "ok"}


class SqlRequest(BaseModel):
    sql: str
    max_rows: int = 500


_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|ATTACH)\b",
    re.IGNORECASE,
)


@app.post("/finance/sql")
def finance_sql(req: SqlRequest):
    cleaned = req.sql.strip().lstrip(";").strip()
    if not re.match(r"^\s*(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return {"error": "Only SELECT statements are allowed.", "sql": req.sql}
    if _FORBIDDEN.search(cleaned):
        return {"error": "Forbidden keyword detected in SQL.", "sql": req.sql}
    try:
        cur = _sqlite_conn.cursor()
        cur.execute(cleaned)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(min(req.max_rows, 1000))
        return {
            "columns": cols,
            "row_count": len(rows),
            "rows": [dict(zip(cols, r)) for r in rows],
        }
    except Exception as exc:  # noqa: BLE001 - surface as a normal error payload
        return {"error": str(exc), "sql": req.sql}


@app.get("/finance/raw")
def finance_raw():
    cur = _sqlite_conn.cursor()
    cur.execute("SELECT * FROM rechnung")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


@app.get("/finance/invoices")
def finance_invoices():
    """Aggregated KPIs by year — kept for parity with the original
    BI_Service_Falkner spec; not currently called by the frontend."""
    cur = _sqlite_conn.cursor()
    cur.execute(
        "SELECT year, COUNT(*) AS invoices, ROUND(SUM(BETRAG),2) AS total_eur, "
        "ROUND(SUM(paid_amount),2) AS paid_eur FROM rechnung GROUP BY year ORDER BY year"
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


@app.get("/finance/labour")
def finance_labour():
    return []


@app.get("/finance/liabilities")
def finance_liabilities():
    return []
