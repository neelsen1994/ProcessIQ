"""
DB connection helpers — reads from env vars via python-dotenv.

For PostgreSQL:
  Tries psycopg2 first; falls back to pg8000 if psycopg2 is not installed.

For Firebird:
  Returns a FirebirdConnection (lightweight wrapper that holds connection params).
  Actual queries run via docker exec isql (subprocess); no native Firebird driver
  needed.  Set DB_ENGINE=firebird in your .env to activate this path.
"""
from __future__ import annotations

import os
import subprocess
from typing import Any, Optional

_DOCKER = os.getenv("DOCKER", "/usr/bin/docker")

from dotenv import load_dotenv

load_dotenv()  # reads .env if present

# ─── Backend selection (PostgreSQL) ───────────────────────────────────────────

try:
    import psycopg2
    import psycopg2.extras
    _PG_BACKEND = "psycopg2"
except ImportError:
    try:
        import pg8000
        _PG_BACKEND = "pg8000"
    except ImportError:
        _PG_BACKEND = None  # neither installed; Firebird-only mode is still usable


# ─── FirebirdConnection — lightweight param holder ────────────────────────────

class FirebirdConnection:
    """
    A minimal connection-like object for Firebird databases accessed via
    docker exec isql.  Implements close() as a no-op (subprocess-based).
    """
    def __init__(
        self,
        container: str,
        host: str,
        port: int,
        db_path: str,
        user: str,
        password: str,
    ) -> None:
        self.container = container
        self.host = host
        self.port = port
        self.db_path = db_path
        self.user = user
        self.password = password

    def close(self) -> None:
        pass  # No persistent connection to close

    def cursor(self):
        raise NotImplementedError(
            "FirebirdConnection does not support a generic cursor. "
            "Use firebird_schema.introspect_schema_firebird() for introspection."
        )

    def __repr__(self) -> str:
        return (
            f"FirebirdConnection(container={self.container!r}, "
            f"host={self.host!r}:{self.port}, db={self.db_path!r})"
        )


# ─── Parameter helpers ────────────────────────────────────────────────────────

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


def _get_firebird_params(
    host: Optional[str] = None,
    port: Optional[int] = None,
    db_name: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
    fb_container: Optional[str] = None,
) -> dict:
    """Read Firebird connection params.

    Uses FB_* env vars rather than DB_* so multi-engine deployments (Client A on
    Postgres *and* Client B on Firebird in the same backend) don't inherit
    the Postgres host/port. DB_* are honoured only as a last-resort fallback
    for legacy Firebird-only setups.
    """
    return {
        "container": fb_container or os.getenv("FB_CONTAINER", "firebird_db"),
        "host":     host or os.getenv("FB_HOST", "localhost"),
        "port":     int(port or os.getenv("FB_PORT", "3050")),
        "db_path":  db_name or os.getenv("FB_DB_PATH", "/firebird/data/DB_RESTORED.FDB"),
        "user":     user or os.getenv("FB_USER", "SYSDBA"),
        "password": password or os.getenv("FB_PASSWORD", "masterkey"),
    }


# ─── Public API ───────────────────────────────────────────────────────────────

def get_connection(
    host: Optional[str] = None,
    port: Optional[int] = None,
    db_name: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
    engine: Optional[str] = None,
    fb_container: Optional[str] = None,
) -> Any:
    """
    Open a new DB connection.  Caller is responsible for closing it.

    engine: "postgres" (default) or "firebird".  Falls back to DB_ENGINE env var.
    """
    resolved_engine = (engine or os.getenv("DB_ENGINE", "postgres")).lower()

    if resolved_engine == "firebird":
        p = _get_firebird_params(host, port, db_name, user, password, fb_container)
        return FirebirdConnection(**p)

    # PostgreSQL path
    if _PG_BACKEND is None:
        raise ImportError(
            "Neither psycopg2 nor pg8000 is installed. "
            "Install psycopg2-binary or pg8000."
        )
    p = _get_params(host, port, db_name, user, password)
    if _PG_BACKEND == "psycopg2":
        return psycopg2.connect(
            host=p["host"],
            port=p["port"],
            dbname=p["db_name"],
            user=p["user"],
            password=p["password"],
        )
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
    engine: Optional[str] = None,
    fb_container: Optional[str] = None,
) -> tuple[bool, str]:
    """Try to connect; return (success, version_or_error_message)."""
    resolved_engine = (engine or os.getenv("DB_ENGINE", "postgres")).lower()

    if resolved_engine == "firebird":
        return _test_firebird_connection(host, port, db_name, user, password, fb_container)

    # PostgreSQL path
    try:
        conn = get_connection(host, port, db_name, user, password, engine="postgres")
        cur = conn.cursor()
        cur.execute("SELECT version()")
        version = cur.fetchone()[0]
        cur.close()
        conn.close()
        return True, version
    except Exception as exc:
        return False, str(exc)


def _test_firebird_connection(
    host: Optional[str] = None,
    port: Optional[int] = None,
    db_name: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
    fb_container: Optional[str] = None,
) -> tuple[bool, str]:
    """Test a Firebird connection via docker exec isql."""
    p = _get_firebird_params(host, port, db_name, user, password, fb_container)
    fb_isql = os.getenv("FB_ISQL", "/usr/local/firebird/bin/isql")
    dsn = f"{p['host']}/{p['port']}:{p['db_path']}"
    sql = "SELECT FIRST 1 TRIM(RDB$RELATION_NAME) FROM RDB$RELATIONS WHERE RDB$SYSTEM_FLAG = 0;\nQUIT;"
    cmd = [
        _DOCKER, "exec", "-i", p["container"],
        fb_isql, "-q", "-user", p["user"], "-password", p["password"], dsn,
    ]
    try:
        result = subprocess.run(
            cmd, input=sql, capture_output=True, text=True, timeout=30
        )
        if result.returncode in (0, 1) and result.stdout.strip():
            return True, f"Firebird connection OK via docker exec ({p['container']})"
        return False, result.stderr.strip() or "No output from isql"
    except Exception as exc:
        return False, str(exc)
