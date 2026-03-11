"""
End-to-end test of the preprocessing pipeline:
  Step 1 — Schema introspection + relationship inference
  Step 2 — LLM table descriptions (3 tables only)
  Step 3 — Save all to artifacts/{run_id}/

Run from project root:
  conda run -n fastapi python test_pipeline.py
"""
import os
import sys
import json
import logging

# ── path setup ────────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.abspath(__file__))
FASTAPI_DIR = os.path.join(ROOT, "server_fastapi")
sys.path.insert(0, FASTAPI_DIR)

# ── env vars (DB + Ollama) ────────────────────────────────────────────────────
os.environ.setdefault("DB_HOST",     "141.79.71.206")
os.environ.setdefault("DB_PORT",     "5433")
os.environ.setdefault("DB_NAME",     "kotyza")
os.environ.setdefault("DB_USER",     "dsen1")
os.environ.setdefault("DB_PASSWORD", "DsEn1_dev_KINCHI")
os.environ.setdefault("OLLAMA_HOST", "http://localhost:1143")
os.environ.setdefault("OLLAMA_MODEL","mistral:latest")
# artifacts go into server_fastapi/artifacts/
os.environ.setdefault("ARTIFACTS_DIR", os.path.join(FASTAPI_DIR, "artifacts"))

# ── logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
log = logging.getLogger("test_pipeline")

# ── imports (after path + env setup) ─────────────────────────────────────────
from app.db.connection import get_connection, test_connection
from app.db.schema import introspect_schema
from app.db.relationships import infer_relationships
from app.db.descriptions import describe_tables
from app.db.artifacts import new_run_id, save_artifact

# ═════════════════════════════════════════════════════════════════════════════
# STEP 0 — connectivity check
# ═════════════════════════════════════════════════════════════════════════════
log.info("=" * 60)
log.info("STEP 0 — DB connectivity check")
ok, msg = test_connection()
if not ok:
    log.error("Cannot connect to DB: %s", msg)
    sys.exit(1)
log.info("DB OK: %s", msg[:80])

# open a persistent connection for the rest of the run
conn = get_connection()

# ═════════════════════════════════════════════════════════════════════════════
# STEP 1 — Schema introspection + relationship inference
# ═════════════════════════════════════════════════════════════════════════════
log.info("=" * 60)
log.info("STEP 1 — Schema introspection")
tables = introspect_schema(conn, skip_empty_tables=True)
log.info("Introspected %d non-empty tables", len(tables))

# quick sanity print: first 5 table names
for t in tables[:5]:
    log.info("  table: %s.%s  rows~%s  cols=%d",
             t["schema"], t["table"], t.get("row_count", "?"), len(t.get("columns_meta", [])))

log.info("-" * 40)
log.info("STEP 1b — Relationship inference")
rel_graph = infer_relationships(tables, validate_data=False)
edges = rel_graph.get("edges", [])
log.info("Inferred %d relationship edges", len(edges))
# print top-10 edges
for e in edges[:10]:
    log.info("  %s.%s -> %s.%s  conf=%.2f  via=%s",
             e["from_table"], e["from_column"],
             e["to_table"],   e["to_column"],
             e["confidence"], e.get("source", "?"))

# ═════════════════════════════════════════════════════════════════════════════
# STEP 2 — LLM table descriptions (3 tables)
# ═════════════════════════════════════════════════════════════════════════════
log.info("=" * 60)
log.info("STEP 2 — LLM descriptions for 3 key tables")

# pick 3 well-known ERP tables; fall back to first 3 if not present
PRIORITY = ["zeiterfassung", "kd", "rgausgang"]
table_map = {t["table"]: t for t in tables}

chosen = []
for name in PRIORITY:
    if name in table_map:
        chosen.append(table_map[name])
if len(chosen) < 3:
    for t in tables:
        if t not in chosen:
            chosen.append(t)
        if len(chosen) == 3:
            break

log.info("Describing tables: %s", [t["table"] for t in chosen])
descriptions = describe_tables(
    chosen,
    model=os.environ["OLLAMA_MODEL"],
    ollama_base_url=os.environ["OLLAMA_HOST"],
    temperature=0.2,
    timeout=300,
)

for d in descriptions:
    if "error" in d:
        log.warning("  %s — ERROR: %s", d["_table"], d["error"])
    else:
        log.info("  %s — %s (confidence=%.2f)",
                 d["_table"],
                 d.get("table_purpose", "")[:80],
                 d.get("confidence", 0))

# ═════════════════════════════════════════════════════════════════════════════
# STEP 3 — Save artifacts
# ═════════════════════════════════════════════════════════════════════════════
log.info("=" * 60)
log.info("STEP 3 — Saving artifacts")
run_id = new_run_id()
log.info("run_id = %s", run_id)

# introspect.json — table list without sample rows to keep size small
introspect_payload = [
    {k: v for k, v in t.items() if k != "sample"}
    for t in tables
]
p1 = save_artifact(run_id, "introspect.json", introspect_payload)
log.info("Saved introspect.json  -> %s", p1)

p2 = save_artifact(run_id, "relationships.json", rel_graph)
log.info("Saved relationships.json -> %s", p2)

p3 = save_artifact(run_id, "descriptions.json", descriptions)
log.info("Saved descriptions.json -> %s", p3)

conn.close()

# ── final summary ─────────────────────────────────────────────────────────────
log.info("=" * 60)
log.info("DONE")
log.info("  Tables introspected : %d", len(tables))
log.info("  Relationship edges  : %d", len(edges))
log.info("  Tables described    : %d (errors: %d)",
         len(descriptions),
         sum(1 for d in descriptions if "error" in d))
log.info("  Artifacts at        : %s/%s/", os.environ["ARTIFACTS_DIR"], run_id)
