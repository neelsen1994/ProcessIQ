"""
Safe read-only SQL execution.  Four implementations:
  - execute_sql_safe              → PostgreSQL (psycopg2 / pg8000)
  - execute_sql_safe_firebird     → Firebird via docker exec isql
  - execute_sql_safe_mysql        → MySQL (mysql.connector) — Client C/procmine
  - execute_sql_safe_client_c_csv  → SQLite via Client C FastAPI /finance/sql — RECHNUNG CSV

All return the same dict shape: {columns, row_count, rows} or {error, sql}.
Shared by /chat/v2 and the MCP server tools.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict

from app.db.connection import get_connection, _get_firebird_params

CLIENT_C_BI_URL = os.getenv("CLIENT_C_BI_URL", "http://localhost:8007")


def _get_mysql_connection():
    import mysql.connector
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "mysql_server"),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", "YourPassword"),
        database=os.getenv("MYSQL_DATABASE", "procmine"),
        connection_timeout=30,
    )


def execute_sql_safe(sql: str, max_rows: int = 500) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query against PostgreSQL.
    """
    cleaned = sql.strip().lstrip(";").strip()

    # Allow both plain SELECT and CTEs (WITH ... AS (...) SELECT ...).
    if not re.match(r"^\s*(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return {"error": "Only SELECT statements are allowed.", "sql": sql}

    forbidden = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY|SET\s+ROLE|pg_exec)\b",
        re.IGNORECASE,
    )
    if forbidden.search(cleaned):
        return {"error": "Forbidden keyword detected in SQL.", "sql": sql}

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SET LOCAL statement_timeout = '30s'")
        cur.execute(cleaned)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(max_rows)
        cur.close()
        return {
            "columns": cols,
            "row_count": len(rows),
            "rows": [
                dict(zip(cols, [str(v) if v is not None else None for v in r]))
                for r in rows
            ],
        }
    except Exception as exc:
        return {"error": str(exc), "sql": sql}
    finally:
        conn.close()


def execute_sql_safe_firebird(sql: str, max_rows: int = 500) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query against Firebird via docker exec isql.
    Uses the same FB_* env vars as the preprocessing pipeline.
    """
    # Import here to avoid circular deps; firebird_schema is a heavyweight module.
    from app.db.firebird_schema import _run_isql, _parse_isql_output

    cleaned = sql.strip().rstrip(";").strip()

    if not re.match(r"^\s*(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return {"error": "Only SELECT statements are allowed.", "sql": sql}

    forbidden = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b",
        re.IGNORECASE,
    )
    if forbidden.search(cleaned):
        return {"error": "Forbidden keyword detected in SQL.", "sql": sql}

    p = _get_firebird_params()
    fb = {
        "container": p["container"],
        "host":      p["host"],
        "port":      p["port"],
        "db_path":   p["db_path"],
        "user":      p["user"],
        "password":  p["password"],
    }
    try:
        output = _run_isql(cleaned, **fb)
        col_names, rows = _parse_isql_output(output)
        if not col_names:
            # isql returned no result set — could be an empty table or DDL echo.
            return {"columns": [], "row_count": 0, "rows": []}
        capped = rows[:max_rows]
        return {
            "columns": col_names,
            "row_count": len(capped),
            "rows": [
                {c: (v if v is not None else None) for c, v in zip(col_names, r)}
                for r in capped
            ],
        }
    except Exception as exc:
        return {"error": str(exc), "sql": sql}


def execute_sql_safe_client_c_csv(sql: str, max_rows: int = 500) -> Dict[str, Any]:
    """Execute read-only SQL against the Client C RECHNUNG CSV via the Client C
    FastAPI SQLite endpoint at /finance/sql. The RECHNUNG table has columns:
    RNUMMER, project_id, KUNDENNR, invoice_date, BETRAG, paid_amount, netto,
    BUCHUNGSDA, typ, difference_FAELLIG_LASTPAYDATE, status, year, month, quarter.
    Uses standard SQLite SQL syntax (LIMIT N, strftime() for dates).
    """
    import httpx

    cleaned = sql.strip().lstrip(";").strip()
    if not re.match(r"^\s*(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return {"error": "Only SELECT statements are allowed.", "sql": sql}

    try:
        resp = httpx.post(
            f"{CLIENT_C_BI_URL}/finance/sql",
            json={"sql": cleaned, "max_rows": min(max_rows, 1000)},
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        return {"error": f"Client C CSV service unreachable: {exc}", "sql": sql}


def execute_sql_safe_mysql(sql: str, max_rows: int = 500) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query against the Client C MySQL (procmine) database.
    """
    cleaned = sql.strip().lstrip(";").strip()

    if not re.match(r"^\s*(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return {"error": "Only SELECT statements are allowed.", "sql": sql}

    forbidden = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b",
        re.IGNORECASE,
    )
    if forbidden.search(cleaned):
        return {"error": "Forbidden keyword detected in SQL.", "sql": sql}

    conn = _get_mysql_connection()
    try:
        cur = conn.cursor()
        cur.execute("SET SESSION MAX_EXECUTION_TIME=30000")
        cur.execute(cleaned)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(max_rows)
        cur.close()
        return {
            "columns": cols,
            "row_count": len(rows),
            "rows": [
                dict(zip(cols, [str(v) if v is not None else None for v in r]))
                for r in rows
            ],
        }
    except Exception as exc:
        return {"error": str(exc), "sql": sql}
    finally:
        conn.close()
