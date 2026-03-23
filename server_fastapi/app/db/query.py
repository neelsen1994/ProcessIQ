"""
Safe read-only SQL execution against the connected PostgreSQL database.
Shared by /chat/v2 and the MCP server tools.
"""
from __future__ import annotations

import re
from typing import Any, Dict

from app.db.connection import get_connection


def execute_sql_safe(sql: str, max_rows: int = 500) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query.  Returns a dict with 'columns', 'row_count',
    and 'rows' on success, or 'error' on failure.
    """
    cleaned = sql.strip().lstrip(";").strip()

    if not re.match(r"^\s*SELECT\b", cleaned, re.IGNORECASE):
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
