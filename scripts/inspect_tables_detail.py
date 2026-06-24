#############################################################################################################
# This script connects to the Postgres database, retrieves metadata about all user tables (schemas, columns,
# primary keys, foreign keys, unique constraints, indexes), and also fetches a sample row from each table.
# The output is printed as a JSON array to stdout, which can be redirected to a file (e.g., inspect_tables_detail.json).
# This is an enhanced version of inspect_tables.py, which only retrieved basic table and column info without samples or constraints.
#############################################################################################################
import json
import pg8000
import os

HOST     = os.getenv("PGHOST")
PORT     = int(os.getenv("PGPORT", "5432"))
DATABASE = os.getenv("PGDATABASE")
USER     = os.getenv("PGUSER")
PASSWORD = os.getenv("PGPASSWORD")

conn = pg8000.connect(host=HOST, port=PORT, database=DATABASE, user=USER, password=PASSWORD)
cur = conn.cursor()

# 1) all user tables
cur.execute("""
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_type='BASE TABLE'
  AND table_schema NOT IN ('pg_catalog','information_schema')
ORDER BY table_schema, table_name
""")
tables = cur.fetchall()

def fetch_column_metadata(schema: str, table: str):
    cur.execute("""
    SELECT
        column_name,
        data_type,
        udt_name,
        is_nullable,
        column_default,
        character_maximum_length,
        numeric_precision,
        numeric_scale,
        datetime_precision
    FROM information_schema.columns
    WHERE table_schema = %s AND table_name = %s
    ORDER BY ordinal_position
    """, (schema, table))
    cols = []
    for r in cur.fetchall():
        cols.append({
            "name": r[0],
            "data_type": r[1],         # e.g., integer, timestamp without time zone, text
            "udt_name": r[2],          # e.g., int4, timestamptz, varchar
            "nullable": (r[3] == "YES"),
            "default": r[4],
            "char_max_len": r[5],
            "numeric_precision": r[6],
            "numeric_scale": r[7],
            "datetime_precision": r[8],
        })
    return cols

def fetch_primary_key(schema: str, table: str):
    cur.execute("""
    SELECT kcu.column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name
     AND tc.table_schema = kcu.table_schema
     AND tc.table_name = kcu.table_name
    WHERE tc.constraint_type = 'PRIMARY KEY'
      AND tc.table_schema = %s
      AND tc.table_name = %s
    ORDER BY kcu.ordinal_position
    """, (schema, table))
    return [r[0] for r in cur.fetchall()]

def fetch_foreign_keys(schema: str, table: str):
    """
    Returns list of:
      {constraint, column, ref_schema, ref_table, ref_column}
    """
    cur.execute("""
    SELECT
        tc.constraint_name,
        kcu.column_name,
        ccu.table_schema AS foreign_table_schema,
        ccu.table_name   AS foreign_table_name,
        ccu.column_name  AS foreign_column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name
     AND tc.table_schema = kcu.table_schema
    JOIN information_schema.constraint_column_usage ccu
      ON ccu.constraint_name = tc.constraint_name
     AND ccu.table_schema = tc.table_schema
    WHERE tc.constraint_type = 'FOREIGN KEY'
      AND tc.table_schema = %s
      AND tc.table_name = %s
    ORDER BY tc.constraint_name, kcu.ordinal_position
    """, (schema, table))
    fks = []
    for r in cur.fetchall():
        fks.append({
            "constraint": r[0],
            "column": r[1],
            "ref_schema": r[2],
            "ref_table": r[3],
            "ref_column": r[4],
        })
    return fks

def fetch_unique_constraints(schema: str, table: str):
    cur.execute("""
    SELECT
        tc.constraint_name,
        kcu.column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name
     AND tc.table_schema = kcu.table_schema
     AND tc.table_name = kcu.table_name
    WHERE tc.constraint_type = 'UNIQUE'
      AND tc.table_schema = %s
      AND tc.table_name = %s
    ORDER BY tc.constraint_name, kcu.ordinal_position
    """, (schema, table))
    uniques = {}
    for cname, col in cur.fetchall():
        uniques.setdefault(cname, []).append(col)
    return [{"constraint": k, "columns": v} for k, v in uniques.items()]

def fetch_indexes(schema: str, table: str):
    """
    Postgres-specific index summary (name + columns).
    """
    cur.execute("""
    SELECT
        i.relname AS index_name,
        array_agg(a.attname ORDER BY x.n) AS columns
    FROM pg_class t
    JOIN pg_namespace ns ON ns.oid = t.relnamespace
    JOIN pg_index ix ON ix.indrelid = t.oid
    JOIN pg_class i ON i.oid = ix.indexrelid
    JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS x(attnum, n) ON TRUE
    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = x.attnum
    WHERE ns.nspname = %s
      AND t.relname = %s
    GROUP BY i.relname
    ORDER BY i.relname
    """, (schema, table))
    idxs = []
    for name, cols in cur.fetchall():
        idxs.append({"name": name, "columns": list(cols) if cols else []})
    return idxs

result = []
for schema, table in tables:
    # check non-empty
    try:
        cur.execute(f'SELECT EXISTS (SELECT 1 FROM "{schema}"."{table}" LIMIT 1)')
        has_rows = cur.fetchone()[0]
    except Exception:
        continue
    if not has_rows:
        continue

    # row count
    cur.execute(f'SELECT COUNT(*) FROM "{schema}"."{table}"')
    row_count = cur.fetchone()[0]

    # sample row
    sample = None
    try:
        cur.execute(f'SELECT * FROM "{schema}"."{table}" LIMIT 1')
        sample_row = cur.fetchone()
        if sample_row is not None:
            colnames = [d[0] for d in cur.description]
            sample = {c: v for c, v in zip(colnames, sample_row)}
    except Exception:
        sample = None

    columns_meta = fetch_column_metadata(schema, table)
    pk_cols = fetch_primary_key(schema, table)
    fk_info = fetch_foreign_keys(schema, table)
    uniq_info = fetch_unique_constraints(schema, table)
    idx_info = fetch_indexes(schema, table)

    # convenience: old "columns" list
    cols = [c["name"] for c in columns_meta]

    result.append({
        "schema": schema,
        "table": table,
        "row_count": row_count,
        "columns": cols,
        "columns_meta": columns_meta,
        "primary_key": pk_cols,
        "foreign_keys": fk_info,
        "unique_constraints": uniq_info,
        "indexes": idx_info,
        "sample": sample,
    })

print(json.dumps(result, indent=2, default=str))

cur.close()
conn.close()