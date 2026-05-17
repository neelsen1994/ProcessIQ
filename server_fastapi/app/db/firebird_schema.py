"""
Firebird schema introspection via docker exec isql.

Replaces schema.py for Firebird databases where the native fdb/firebird-driver
cannot be used (Firebird 5.x client libraries require glibc 2.36+ which may
not be available on the host).

Uses batch RDB$ catalog queries executed in a single isql subprocess call each,
so introspecting 550+ tables costs only ~4 subprocess roundtrips instead of
4 × N = 2200+ calls.

Output format mirrors schema.py:introspect_schema() so the rest of the pipeline
(relationships, recipes, perspectives) works unchanged.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ─── Firebird field-type ID → readable name ───────────────────────────────────
_FB_TYPE_MAP: Dict[int, str] = {
    7:   "smallint",
    8:   "integer",
    9:   "quad",
    10:  "float",
    11:  "double precision",
    12:  "date",
    13:  "time",
    14:  "char",
    16:  "bigint",
    23:  "boolean",
    27:  "double precision",
    35:  "timestamp",
    37:  "varchar",
    40:  "cstring",
    261: "blob",
}

_FB_ISQL   = os.getenv("FB_ISQL",   "/usr/local/firebird/bin/isql")
_DOCKER    = os.getenv("DOCKER",    "/usr/bin/docker")


# ─── Low-level isql helpers ───────────────────────────────────────────────────

def _run_isql(sql: str, container: str, host: str, port: int,
              db_path: str, user: str, password: str) -> str:
    """Execute SQL via docker exec isql and return stdout."""
    dsn = f"{host}/{port}:{db_path}"
    script = sql.strip().rstrip(";").rstrip() + ";\nQUIT;"
    cmd = [
        _DOCKER, "exec", "-i", container,
        _FB_ISQL, "-q", "-user", user, "-password", password, dsn,
    ]
    result = subprocess.run(
        cmd, input=script, capture_output=True, text=True, timeout=300
    )
    if result.returncode not in (0, 1):
        snippet = result.stderr[:300] if result.stderr else "(no stderr)"
        raise RuntimeError(f"isql failed (rc={result.returncode}): {snippet}")
    return result.stdout


def _parse_isql_output(output: str) -> Tuple[List[str], List[List[Optional[str]]]]:
    """
    Parse isql fixed-width output into (column_names, rows).

    isql format:
        COL1    COL2    COL3
        ======= ======= =======
        val1    val2    val3
        ...

    isql reprints headers every ~50 rows; those are silently skipped.
    Returns empty ([], []) when no separator line is found.
    """
    lines = output.splitlines()

    # Locate first separator line (=====...) and derive column boundaries
    sep_idx: Optional[int] = None
    segments: List[Tuple[int, int]] = []

    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if stripped and re.match(r"^=+(\s+=+)*\s*$", stripped):
            sep_idx = i
            pos = 0
            for seg in stripped.split():
                start = stripped.index(seg, pos)
                end = start + len(seg)
                segments.append((start, end))
                pos = end
            break

    if sep_idx is None or not segments:
        return [], []

    # Column names from the line immediately before the separator
    header_line = lines[sep_idx - 1].rstrip() if sep_idx > 0 else ""
    col_names: List[str] = []
    for i, (start, end) in enumerate(segments):
        name = (
            header_line[start:].strip()
            if i == len(segments) - 1
            else header_line[start:end].strip()
        )
        col_names.append(name or f"col{i}")

    # Data rows (skip repeated separator + header lines)
    rows: List[List[Optional[str]]] = []
    for line in lines[sep_idx + 1:]:
        stripped = line.rstrip()
        if not stripped:
            continue
        # Repeated separator
        if re.match(r"^=+(\s+=+)*\s*$", stripped):
            continue
        # Repeated header
        if stripped.strip() == header_line.strip() and header_line.strip():
            continue

        row: List[Optional[str]] = []
        for i, (start, end) in enumerate(segments):
            if start >= len(stripped):
                row.append(None)
            elif i == len(segments) - 1:
                val = stripped[start:].strip()
                row.append(None if val in ("<null>", "") else val)
            else:
                val = stripped[start:end].strip()
                row.append(None if val in ("<null>", "") else val)
        rows.append(row)

    return col_names, rows


# ─── Batch catalog queries ────────────────────────────────────────────────────

def _get_all_tables(fb: Dict[str, Any]) -> List[str]:
    """Return sorted list of user table names."""
    sql = """
SELECT TRIM(RDB$RELATION_NAME) AS TABLE_NAME
FROM RDB$RELATIONS
WHERE RDB$SYSTEM_FLAG = 0
  AND RDB$VIEW_BLR IS NULL
ORDER BY RDB$RELATION_NAME
"""
    output = _run_isql(sql, **fb)
    _, rows = _parse_isql_output(output)
    return [r[0] for r in rows if r and r[0]]


def _get_all_columns(fb: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """
    Return {table_name: [col_meta, ...]} for all user tables in one query.

    col_meta keys match schema.py:fetch_column_metadata() output.
    """
    sql = """
SELECT
  TRIM(rf.RDB$RELATION_NAME)      AS TABLE_NAME,
  TRIM(rf.RDB$FIELD_NAME)         AS COLUMN_NAME,
  ft.RDB$FIELD_TYPE               AS FIELD_TYPE,
  ft.RDB$FIELD_LENGTH             AS FIELD_LENGTH,
  COALESCE(rf.RDB$NULL_FLAG, 0)   AS NOT_NULL,
  rf.RDB$FIELD_POSITION           AS FIELD_POS,
  ft.RDB$CHARACTER_LENGTH         AS CHAR_LEN,
  ft.RDB$FIELD_PRECISION          AS PRECISION_VAL,
  ft.RDB$FIELD_SCALE              AS SCALE_VAL
FROM RDB$RELATION_FIELDS rf
JOIN RDB$FIELDS ft
  ON ft.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE
JOIN RDB$RELATIONS r
  ON r.RDB$RELATION_NAME = rf.RDB$RELATION_NAME
WHERE r.RDB$SYSTEM_FLAG = 0
  AND r.RDB$VIEW_BLR IS NULL
ORDER BY rf.RDB$RELATION_NAME, rf.RDB$FIELD_POSITION
"""
    output = _run_isql(sql, **fb)
    col_names, rows = _parse_isql_output(output)

    result: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not row or row[0] is None:
            continue
        table = row[0]
        try:
            field_type_id = int(row[2]) if row[2] is not None else 0
        except (ValueError, TypeError):
            field_type_id = 0

        data_type = _FB_TYPE_MAP.get(field_type_id, f"type_{field_type_id}")

        try:
            field_len = int(row[3]) if row[3] is not None else None
        except (ValueError, TypeError):
            field_len = None

        try:
            char_len = int(row[6]) if row[6] is not None else None
        except (ValueError, TypeError):
            char_len = None

        try:
            precision = int(row[7]) if row[7] is not None else None
        except (ValueError, TypeError):
            precision = None

        try:
            scale = abs(int(row[8])) if row[8] is not None else None
        except (ValueError, TypeError):
            scale = None

        not_null = row[4] not in (None, "0", "")
        col_name = row[1] if row[1] else f"col_{len(result[table])}"

        result[table].append({
            "name": col_name,
            "data_type": data_type,
            "udt_name": data_type,         # mirror data_type (no PG-style UDT names)
            "nullable": not not_null,
            "default": None,
            "char_max_len": char_len or field_len,
            "numeric_precision": precision,
            "numeric_scale": scale,
            "datetime_precision": None,
        })

    return dict(result)


def _get_all_pks(fb: Dict[str, Any]) -> Dict[str, List[str]]:
    """Return {table_name: [pk_col, ...]} for all user tables."""
    sql = """
SELECT
  TRIM(rc.RDB$RELATION_NAME)  AS TABLE_NAME,
  TRIM(iseg.RDB$FIELD_NAME)   AS COLUMN_NAME,
  iseg.RDB$FIELD_POSITION     AS FIELD_POS
FROM RDB$RELATION_CONSTRAINTS rc
JOIN RDB$INDEX_SEGMENTS iseg
  ON iseg.RDB$INDEX_NAME = rc.RDB$INDEX_NAME
WHERE rc.RDB$CONSTRAINT_TYPE = 'PRIMARY KEY'
ORDER BY rc.RDB$RELATION_NAME, iseg.RDB$FIELD_POSITION
"""
    output = _run_isql(sql, **fb)
    _, rows = _parse_isql_output(output)

    result: Dict[str, List[str]] = defaultdict(list)
    for row in rows:
        if row and row[0] and row[1]:
            result[row[0]].append(row[1])
    return dict(result)


def _get_all_fks(fb: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Return {table_name: [fk_dict, ...]} for all user tables."""
    sql = """
SELECT
  TRIM(rc.RDB$RELATION_NAME)   AS FROM_TABLE,
  TRIM(iseg.RDB$FIELD_NAME)    AS FROM_COLUMN,
  TRIM(rc2.RDB$RELATION_NAME)  AS TO_TABLE,
  TRIM(iseg2.RDB$FIELD_NAME)   AS TO_COLUMN,
  TRIM(rc.RDB$CONSTRAINT_NAME) AS CONSTRAINT_NAME,
  iseg.RDB$FIELD_POSITION      AS FIELD_POS
FROM RDB$RELATION_CONSTRAINTS rc
JOIN RDB$REF_CONSTRAINTS ref
  ON ref.RDB$CONSTRAINT_NAME = rc.RDB$CONSTRAINT_NAME
JOIN RDB$RELATION_CONSTRAINTS rc2
  ON rc2.RDB$CONSTRAINT_NAME = ref.RDB$CONST_NAME_UQ
JOIN RDB$INDEX_SEGMENTS iseg
  ON iseg.RDB$INDEX_NAME = rc.RDB$INDEX_NAME
JOIN RDB$INDEX_SEGMENTS iseg2
  ON iseg2.RDB$INDEX_NAME = rc2.RDB$INDEX_NAME
 AND iseg2.RDB$FIELD_POSITION = iseg.RDB$FIELD_POSITION
JOIN RDB$RELATIONS r
  ON r.RDB$RELATION_NAME = rc.RDB$RELATION_NAME
WHERE rc.RDB$CONSTRAINT_TYPE = 'FOREIGN KEY'
  AND r.RDB$SYSTEM_FLAG = 0
ORDER BY rc.RDB$RELATION_NAME, rc.RDB$CONSTRAINT_NAME, iseg.RDB$FIELD_POSITION
"""
    output = _run_isql(sql, **fb)
    _, rows = _parse_isql_output(output)

    result: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not row or row[0] is None:
            continue
        from_table = row[0]
        result[from_table].append({
            "constraint": row[4] or "",
            "column": row[1] or "",
            "ref_schema": "firebird",   # Firebird has no schema concept; use sentinel
            "ref_table": row[2] or "",
            "ref_column": row[3] or "",
        })
    return dict(result)


def _get_sample_rows(fb: Dict[str, Any], tables: List[str],
                     batch_size: int = 50) -> Dict[str, Optional[Dict[str, Any]]]:
    """
    Fetch one sample row per table.  Tables are batched into groups to limit
    subprocess calls.  Returns {table_name: {col: val} | None}.
    """
    samples: Dict[str, Optional[Dict[str, Any]]] = {}
    # Run in batches to avoid single massive scripts
    for i in range(0, len(tables), batch_size):
        batch = tables[i:i + batch_size]
        parts = [f'SELECT FIRST 1 * FROM "{t}"' for t in batch]
        sql = ";\n".join(parts)
        try:
            output = _run_isql(sql, **fb)
        except Exception as exc:
            logger.warning("Sample batch %d failed: %s", i, exc)
            for t in batch:
                samples[t] = None
            continue

        # Each SELECT FIRST 1 produces its own output block
        # Split on blank lines between blocks
        blocks = re.split(r"\n{2,}", output)
        for j, block in enumerate(blocks):
            if j >= len(batch):
                break
            tname = batch[j]
            col_names, rows = _parse_isql_output(block)
            if col_names and rows:
                samples[tname] = {
                    c: (str(v) if v is not None else None)
                    for c, v in zip(col_names, rows[0])
                }
            else:
                samples[tname] = None
    return samples


# ─── Public API ───────────────────────────────────────────────────────────────

def introspect_schema_firebird(
    conn: Any,
    skip_empty_tables: bool = False,
) -> List[Dict[str, Any]]:
    """
    Introspect a Firebird database and return table-info dicts in the same
    format as schema.py:introspect_schema() — compatible with the full pipeline.

    Args:
        conn: A FirebirdConnection instance (holds container/host/port/db/user/pw).
        skip_empty_tables: If True, tables with no sample row are excluded.
                           Defaults to False (include all — empty-check per table
                           is expensive over subprocess isql).

    Returns:
        List of table-info dicts with keys:
            schema, table, row_count, columns, columns_meta,
            primary_key, foreign_keys, unique_constraints, indexes, sample
    """
    fb = {
        "container": conn.container,
        "host":      conn.host,
        "port":      conn.port,
        "db_path":   conn.db_path,
        "user":      conn.user,
        "password":  conn.password,
    }

    logger.info("Firebird introspection: fetching table list...")
    table_names = _get_all_tables(fb)
    logger.info("Found %d user tables", len(table_names))

    logger.info("Fetching all column metadata in one query...")
    all_columns = _get_all_columns(fb)

    logger.info("Fetching all primary keys...")
    all_pks = _get_all_pks(fb)

    logger.info("Fetching all foreign keys...")
    all_fks = _get_all_fks(fb)

    # Sample rows are optional — skip for speed; set to None if not needed
    all_samples: Dict[str, Optional[Dict[str, Any]]] = {t: None for t in table_names}

    result: List[Dict[str, Any]] = []
    for table in table_names:
        cols_meta = all_columns.get(table, [])
        if not cols_meta:
            # Table exists in RDB$RELATIONS but has no column metadata — skip
            logger.debug("Skipping %s: no column metadata", table)
            continue

        pk_cols = all_pks.get(table, [])
        fk_list = all_fks.get(table, [])
        sample = all_samples.get(table)

        result.append({
            "schema": "firebird",           # Firebird has no schema; sentinel value
            "table": table,
            "row_count": -1,                # Not computed (expensive per-table)
            "columns": [c["name"] for c in cols_meta],
            "columns_meta": cols_meta,
            "primary_key": pk_cols,
            "foreign_keys": fk_list,
            "unique_constraints": [],       # Skipped for speed
            "indexes": [],                  # Skipped for speed
            "sample": sample,
        })

    logger.info(
        "Firebird introspection complete: %d tables returned", len(result)
    )
    return result


# ─── Row sampling for the ER diagram dialog ───────────────────────────────────

def fetch_table_rows_firebird(
    conn: Any,
    table: str,
    limit: int = 100,
) -> Dict[str, Any]:
    """
    Fetch up to `limit` rows from a Firebird table via docker exec isql.

    Returns {"columns": [...], "rows": [{col: val, ...}, ...]}, matching the
    shape of er_diagram.fetch_table_rows() so the JSON contract stays the same.
    """
    fb = {
        "container": conn.container,
        "host":      conn.host,
        "port":      conn.port,
        "db_path":   conn.db_path,
        "user":      conn.user,
        "password":  conn.password,
    }
    safe_table = table.replace('"', '')
    n = max(1, min(int(limit), 500))
    sql = f'SELECT FIRST {n} * FROM "{safe_table}"'
    output = _run_isql(sql, **fb)
    col_names, rows = _parse_isql_output(output)
    return {
        "columns": col_names,
        "rows": [
            {c: v for c, v in zip(col_names, r)}
            for r in rows
        ],
    }
