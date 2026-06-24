#############################################################################################################
# This script connects to the PostgreSQL database, retrieves the list of all tables along with their schemas,
# counts the number of rows in each table, fetches the column names and a sample row, and then outputs this
# information as a JSON array. The output can be redirected to a file (e.g., inspect_tables_simple.json) for further analysis.
#############################################################################################################

import json
import pg8000

HOST     = os.getenv("PGHOST")
PORT     = int(os.getenv("PGPORT", "5432"))
DATABASE = os.getenv("PGDATABASE")
USER     = os.getenv("PGUSER")
PASSWORD = os.getenv("PGPASSWORD")

conn = pg8000.connect(host=HOST, port=PORT, database=DATABASE, user=USER, password=PASSWORD)
cur = conn.cursor()

cur.execute("""
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_type='BASE TABLE'
  AND table_schema NOT IN ('pg_catalog','information_schema')
ORDER BY table_schema, table_name
""")
rows = cur.fetchall()

result = []
for schema, table in rows:
    # check if table has at least one row
    try:
        cur.execute(f"SELECT EXISTS (SELECT 1 FROM \"{schema}\".\"{table}\" LIMIT 1)")
        has = cur.fetchone()[0]
    except Exception as e:
        # skip tables we cannot access
        continue
    if not has:
        continue
    cur.execute(f"SELECT COUNT(*) FROM \"{schema}\".\"{table}\"")
    cnt = cur.fetchone()[0]
    cur.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
        (schema, table),
    )
    cols = [r[0] for r in cur.fetchall()]
    cur.execute(f"SELECT * FROM \"{schema}\".\"{table}\" LIMIT 1")
    sample_row = cur.fetchone()
    sample = None
    if sample_row is not None:
        sample = {col: val for col, val in zip([d[0] for d in cur.description], sample_row)}
    result.append({
        "schema": schema,
        "table": table,
        "row_count": cnt,
        "columns": cols,
        "sample": sample,
    })

print(json.dumps(result, indent=2, default=str))

cur.close()
conn.close()
