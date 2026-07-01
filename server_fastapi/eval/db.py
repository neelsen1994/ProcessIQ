"""Load the synthetic RECHNUNG fixture into an in-memory SQLite table.

Mirrors the load step in Client C's invoice BI service (same table name and
columns) so gold SQL written here is representative of the real service,
without touching any real invoice data.
"""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "rechnung_fixture.csv"

_SCHEMA = """
CREATE TABLE rechnung (
    RNUMMER TEXT,
    KUNDENNR TEXT,
    BETRAG REAL,
    netto REAL,
    paid_amount REAL,
    invoice_date TEXT,
    BUCHUNGSDA TEXT,
    difference_FAELLIG_LASTPAYDATE REAL
)
"""


def load_fixture_db(fixture_path: Path = FIXTURE_PATH) -> sqlite3.Connection:
    if not fixture_path.exists():
        raise FileNotFoundError(
            f"{fixture_path} not found — run `python eval/generate_fixture.py` first."
        )
    conn = sqlite3.connect(":memory:")
    conn.execute(_SCHEMA)
    with open(fixture_path, newline="") as f:
        reader = csv.DictReader(f)
        rows = [
            (
                r["RNUMMER"],
                r["KUNDENNR"],
                float(r["BETRAG"]),
                float(r["netto"]),
                float(r["paid_amount"]),
                r["invoice_date"],
                r["BUCHUNGSDA"],
                float(r["difference_FAELLIG_LASTPAYDATE"]),
            )
            for r in reader
        ]
    conn.executemany("INSERT INTO rechnung VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    return conn


def run_sql(conn: sqlite3.Connection, sql: str) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    result = [dict(zip(cols, row)) for row in cur.fetchall()]
    cur.close()
    return result
