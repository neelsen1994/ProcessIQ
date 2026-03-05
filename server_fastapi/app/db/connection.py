"""
DB connection helpers — reads from env vars via python-dotenv.

Tries psycopg2 first (used by the FastAPI server); falls back to pg8000
(used by the standalone scripts) if psycopg2 is not installed.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from dotenv import load_dotenv

load_dotenv()  # reads .env if present

# ─── Backend selection ────────────────────────────────────────────────────────

try:
    import psycopg2
    import psycopg2.extras
    _BACKEND = "psycopg2"
except ImportError:
    try:
        import pg8000
        _BACKEND = "pg8000"
    except ImportError:
        raise ImportError(
            "Neither psycopg2 nor pg8000 is installed. "
            "Install psycopg2-binary or pg8000."
        )


def _get_params(
    host: Optional[str] = None,
    port: Optional[int] = None,
    db_name: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
) -> dict:
    return {
        "host": host or os.getenv("DB_HOST", "localhost"),
        "port": int(port or os.getenv("DB_PORT", "5432")),
        "db_name": db_name or os.getenv("DB_NAME", ""),
        "user": user or os.getenv("DB_USER", ""),
        "password": password or os.getenv("DB_PASSWORD", ""),
    }


def get_connection(
    host: Optional[str] = None,
    port: Optional[int] = None,
    db_name: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
) -> Any:
    """Open a new DB connection. Caller is responsible for closing it."""
    p = _get_params(host, port, db_name, user, password)
    if _BACKEND == "psycopg2":
        return psycopg2.connect(
            host=p["host"],
            port=p["port"],
            dbname=p["db_name"],
            user=p["user"],
            password=p["password"],
        )
    # pg8000
    return pg8000.connect(
        host=p["host"],
        port=p["port"],
        database=p["db_name"],
        user=p["user"],
        password=p["password"],
    )


def test_connection(
    host: Optional[str] = None,
    port: Optional[int] = None,
    db_name: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
) -> tuple[bool, str]:
    """Try to connect; return (success, version_or_error_message)."""
    try:
        conn = get_connection(host, port, db_name, user, password)
        cur = conn.cursor()
        cur.execute("SELECT version()")
        version = cur.fetchone()[0]
        cur.close()
        conn.close()
        return True, version
    except Exception as exc:
        return False, str(exc)
