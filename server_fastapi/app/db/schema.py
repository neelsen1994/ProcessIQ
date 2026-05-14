"""
Schema introspection for PostgreSQL.
Ports the logic from scripts/inspect_tables_detail.py into reusable functions
that work with a live psycopg2 connection rather than a hardcoded connection.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ─── Per-table metadata helpers ───────────────────────────────────────────────

def fetch_column_metadata(cur, schema: str, table: str) -> List[Dict[str, Any]]:
    cur.execute(
        """
        SELECT
            column_name, data_type, udt_name, is_nullable,
            column_default, character_maximum_length,
            numeric_precision, numeric_scale, datetime_precision
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
        """,
        (schema, table),
    )
    cols = []
    for r in cur.fetchall():
        cols.append(
            {
                "name": r[0],
                "data_type": r[1],
                "udt_name": r[2],
                "nullable": r[3] == "YES",
                "default": r[4],
                "char_max_len": r[5],
                "numeric_precision": r[6],
                "numeric_scale": r[7],
                "datetime_precision": r[8],
            }
        )
    return cols


def fetch_primary_key(cur, schema: str, table: str) -> List[str]:
    cur.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema    = kcu.table_schema
         AND tc.table_name      = kcu.table_name
        WHERE tc.constraint_type = 'PRIMARY KEY'
          AND tc.table_schema    = %s
          AND tc.table_name      = %s
        ORDER BY kcu.ordinal_position
        """,
        (schema, table),
    )
    return [r[0] for r in cur.fetchall()]


def fetch_foreign_keys(cur, schema: str, table: str) -> List[Dict[str, Any]]:
    # Use pg_catalog instead of information_schema — information_schema's
    # constraint_column_usage view does not reliably return the referenced
    # table/column when the FK was defined without a named constraint on the
    # referenced side (common in older or migration-generated schemas).
    cur.execute(
        """
        SELECT
            con.conname                        AS constraint_name,
            a.attname                          AS column_name,
            nf.nspname                         AS ref_schema,
            cf.relname                         AS ref_table,
            af.attname                         AS ref_column
        FROM pg_catalog.pg_constraint con
        JOIN pg_catalog.pg_class c   ON c.oid  = con.conrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_catalog.pg_class cf  ON cf.oid  = con.confrelid
        JOIN pg_catalog.pg_namespace nf ON nf.oid = cf.relnamespace
        JOIN pg_catalog.pg_attribute a
          ON a.attrelid = con.conrelid
         AND a.attnum   = ANY(con.conkey)
        JOIN pg_catalog.pg_attribute af
          ON af.attrelid = con.confrelid
         AND af.attnum   = ANY(con.confkey)
        WHERE con.contype = 'f'
          AND n.nspname   = %s
          AND c.relname   = %s
        ORDER BY con.conname
        """,
        (schema, table),
    )
    fks = []
    for r in cur.fetchall():
        fks.append(
            {
                "constraint": r[0],
                "column": r[1],
                "ref_schema": r[2],
                "ref_table": r[3],
                "ref_column": r[4],
            }
        )
    return fks


def fetch_unique_constraints(cur, schema: str, table: str) -> List[Dict[str, Any]]:
    cur.execute(
        """
        SELECT tc.constraint_name, kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema    = kcu.table_schema
         AND tc.table_name      = kcu.table_name
        WHERE tc.constraint_type = 'UNIQUE'
          AND tc.table_schema    = %s
          AND tc.table_name      = %s
        ORDER BY tc.constraint_name, kcu.ordinal_position
        """,
        (schema, table),
    )
    uniques: Dict[str, List[str]] = {}
    for cname, col in cur.fetchall():
        uniques.setdefault(cname, []).append(col)
    return [{"constraint": k, "columns": v} for k, v in uniques.items()]


def fetch_indexes(cur, schema: str, table: str) -> List[Dict[str, Any]]:
    cur.execute(
        """
        SELECT
            i.relname AS index_name,
            array_agg(a.attname ORDER BY x.n) AS columns
        FROM pg_class t
        JOIN pg_namespace ns ON ns.oid = t.relnamespace
        JOIN pg_index ix     ON ix.indrelid = t.oid
        JOIN pg_class i      ON i.oid = ix.indexrelid
        JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS x(attnum, n) ON TRUE
        JOIN pg_attribute a  ON a.attrelid = t.oid AND a.attnum = x.attnum
        WHERE ns.nspname = %s
          AND t.relname  = %s
        GROUP BY i.relname
        ORDER BY i.relname
        """,
        (schema, table),
    )
    return [
        {"name": row[0], "columns": list(row[1]) if row[1] else []}
        for row in cur.fetchall()
    ]


def fetch_sample_row(cur, schema: str, table: str) -> Optional[Dict[str, Any]]:
    try:
        cur.execute(f'SELECT * FROM "{schema}"."{table}" LIMIT 1')
        row = cur.fetchone()
        if row is None:
            return None
        colnames = [d[0] for d in cur.description]
        return {c: str(v) if v is not None else None for c, v in zip(colnames, row)}
    except Exception as exc:
        logger.warning("Could not fetch sample from %s.%s: %s", schema, table, exc)
        return None


# ─── Full schema introspection ────────────────────────────────────────────────

def introspect_schema(
    conn,
    schemas_to_skip: Tuple[str, ...] = ("pg_catalog", "information_schema"),
    skip_empty_tables: bool = True,
) -> List[Dict[str, Any]]:
    """
    Introspect all user tables and return a list of table-info dicts.

    Automatically delegates to firebird_schema.introspect_schema_firebird()
    when conn is a FirebirdConnection (DB_ENGINE=firebird).
    """
    from app.db.connection import FirebirdConnection
    if isinstance(conn, FirebirdConnection):
        from app.db import firebird_schema
        return firebird_schema.introspect_schema_firebird(
            conn, skip_empty_tables=skip_empty_tables
        )

    cur = conn.cursor()

    placeholders = ",".join(["%s"] * len(schemas_to_skip))
    cur.execute(
        f"""
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE table_type = 'BASE TABLE'
          AND table_schema NOT IN ({placeholders})
        ORDER BY table_schema, table_name
        """,
        list(schemas_to_skip),
    )
    tables: List[Tuple[str, str]] = cur.fetchall()
    logger.info("Found %d tables to introspect", len(tables))

    result = []
    for i, (schema, table) in enumerate(tables, start=1):
        logger.info("[%d/%d] Introspecting %s.%s", i, len(tables), schema, table)

        # Skip empty tables if requested
        if skip_empty_tables:
            try:
                cur.execute(
                    f'SELECT EXISTS (SELECT 1 FROM "{schema}"."{table}" LIMIT 1)'
                )
                has_rows = cur.fetchone()[0]
                if not has_rows:
                    logger.debug("Skipping empty table %s.%s", schema, table)
                    continue
            except Exception as exc:
                logger.warning("Cannot check emptiness of %s.%s: %s", schema, table, exc)
                continue

        # Row count
        try:
            cur.execute(f'SELECT COUNT(*) FROM "{schema}"."{table}"')
            row_count = int(cur.fetchone()[0])
        except Exception:
            row_count = -1

        columns_meta = fetch_column_metadata(cur, schema, table)
        pk_cols = fetch_primary_key(cur, schema, table)
        fk_info = fetch_foreign_keys(cur, schema, table)
        uniq_info = fetch_unique_constraints(cur, schema, table)
        idx_info = fetch_indexes(cur, schema, table)
        sample = fetch_sample_row(cur, schema, table)

        result.append(
            {
                "schema": schema,
                "table": table,
                "row_count": row_count,
                "columns": [c["name"] for c in columns_meta],
                "columns_meta": columns_meta,
                "primary_key": pk_cols,
                "foreign_keys": fk_info,
                "unique_constraints": uniq_info,
                "indexes": idx_info,
                "sample": sample,
            }
        )

    cur.close()
    logger.info("Introspection complete — %d non-empty tables returned", len(result))
    return result
