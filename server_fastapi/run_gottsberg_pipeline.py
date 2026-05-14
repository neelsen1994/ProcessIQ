"""
Run the full onboarding pipeline for the Gottsberg Firebird database.

Executes directly on the host (bypassing the FastAPI container) so that
docker exec isql calls work.  Artifacts are written to ./artifacts/{run_id}/
which is the same directory the container serves via GET /preprocessing/artifacts.

Usage:
    conda run -n fastapi python run_gottsberg_pipeline.py
    conda run -n fastapi python run_gottsberg_pipeline.py --no-llm  # skip LLM step
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import types

# ── Bootstrap: silence dotenv before import ──────────────────────────────────
dotenv_mod = types.ModuleType("dotenv")
dotenv_mod.load_dotenv = lambda *a, **k: None
sys.modules["dotenv"] = dotenv_mod

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

# ── Gottsberg Firebird connection parameters ──────────────────────────────────
FB_CONTAINER = os.getenv("FB_CONTAINER",  "firebird_db")
FB_HOST      = os.getenv("FB_HOST",       "localhost")
FB_PORT      = int(os.getenv("FB_PORT",   "3050"))
FB_DB        = os.getenv("FB_DB",         "/firebird/data/DB_RESTORED.FDB")
FB_USER      = os.getenv("FB_USER",       "SYSDBA")
FB_PASSWORD  = os.getenv("FB_PASSWORD",   "masterkey")

OLLAMA_HOST  = os.getenv("OLLAMA_HOST",  "http://localhost:1143")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")

os.environ["ARTIFACTS_DIR"]     = os.path.join(_HERE, "artifacts")
os.environ["ARTIFACTS_PARTNER"] = "gottsberg"
os.environ["OLLAMA_HOST"]       = OLLAMA_HOST
os.environ["OLLAMA_MODEL"]      = OLLAMA_MODEL
# Point connection env vars at Gottsberg so describe_tables (which calls
# get_connection internally) gets sensible defaults.
os.environ["DB_ENGINE"]     = "firebird"
os.environ["FB_CONTAINER"]  = FB_CONTAINER
os.environ["DB_HOST"]       = FB_HOST
os.environ["DB_PORT"]       = str(FB_PORT)
os.environ["DB_NAME"]       = FB_DB
os.environ["DB_USER"]       = FB_USER
os.environ["DB_PASSWORD"]   = FB_PASSWORD

from app.db.artifacts import new_run_id, save_artifact
from app.db.connection import FirebirdConnection, get_connection, test_connection
from app.db.descriptions import describe_tables
from app.db.perspectives import detect_perspectives
from app.db.recipes import generate_bi_metadata, generate_event_log_recipes
from app.db.relationships import infer_relationships
from app.db.schema import introspect_schema


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def _fb_conn() -> FirebirdConnection:
    return FirebirdConnection(
        container=FB_CONTAINER,
        host=FB_HOST,
        port=FB_PORT,
        db_path=FB_DB,
        user=FB_USER,
        password=FB_PASSWORD,
    )


def run(run_llm: bool = True) -> str:
    run_id = new_run_id()
    logger.info("═══════════════════════════════════════════════════════")
    logger.info("  Gottsberg Firebird — full onboarding pipeline")
    logger.info("  run_id: %s", run_id)
    logger.info("═══════════════════════════════════════════════════════")

    # ── 0. Connection test ────────────────────────────────────────────────────
    ok, msg = test_connection(
        host=FB_HOST, port=FB_PORT, db_name=FB_DB,
        user=FB_USER, password=FB_PASSWORD,
        engine="firebird", fb_container=FB_CONTAINER,
    )
    if not ok:
        logger.error("Connection failed: %s", msg)
        sys.exit(1)
    logger.info("Connection OK: %s", msg)

    # ── 1. Schema introspection ───────────────────────────────────────────────
    t0 = time.time()
    logger.info("[1/6] Introspecting Firebird schema via isql subprocess...")
    conn = _fb_conn()
    tables = introspect_schema(conn)
    conn.close()
    save_artifact(run_id, "introspect.json", tables)
    logger.info("  → %d tables  (%.1fs)", len(tables), time.time() - t0)

    # ── 2. Relationship inference (declared_only — FK constraints from RDB$) ──
    t0 = time.time()
    logger.info("[2/6] Inferring relationships (declared_only)...")
    graph = infer_relationships(tables, mode="declared_only")
    save_artifact(run_id, "relationships.json", graph)
    logger.info(
        "  → %d nodes, %d edges  (%.1fs)",
        len(graph["nodes"]), len(graph["edges"]), time.time() - t0,
    )

    # ── 3. Table descriptions (LLM, optional) ─────────────────────────────────
    descriptions = []
    if run_llm:
        t0 = time.time()
        logger.info("[3/6] Generating table descriptions via LLM...")
        try:
            descriptions = describe_tables(tables, model=OLLAMA_MODEL)
            save_artifact(run_id, "descriptions.json", descriptions)
            logger.info("  → %d descriptions  (%.1fs)", len(descriptions), time.time() - t0)
        except Exception as exc:
            logger.warning("  LLM step failed (skipping): %s", exc)
            descriptions = []
    else:
        logger.info("[3/6] LLM step skipped (--no-llm)")

    # ── 4. Event-log recipes (heuristic, no DB validation for Firebird) ────────
    t0 = time.time()
    logger.info("[4/6] Generating event-log recipes (heuristic only)...")
    recipes = generate_event_log_recipes(tables, descriptions or None, conn=None)
    save_artifact(run_id, "recipes.json", recipes)
    logger.info("  → %d recipes  (%.1fs)", len(recipes), time.time() - t0)

    # ── 5. BI metadata ────────────────────────────────────────────────────────
    t0 = time.time()
    logger.info("[5/6] Generating BI metadata...")
    bi = generate_bi_metadata(tables, descriptions or None)
    save_artifact(run_id, "bi_metadata.json", bi)
    logger.info(
        "  → %d measures, %d dimensions  (%.1fs)",
        len(bi["measures"]), len(bi["dimensions"]), time.time() - t0,
    )

    # ── 6. Process perspectives ───────────────────────────────────────────────
    t0 = time.time()
    logger.info("[6/6] Detecting process perspectives...")
    perspectives = detect_perspectives(
        tables,
        descriptions or None,
        relationships=graph,
        conn=None,
    )
    save_artifact(run_id, "perspectives.json", perspectives)
    logger.info("  → %d perspectives  (%.1fs)", len(perspectives), time.time() - t0)

    # ── Summary ───────────────────────────────────────────────────────────────
    logger.info("═══════════════════════════════════════════════════════")
    logger.info("  Pipeline complete!  run_id: %s", run_id)
    logger.info("  Artifacts: artifacts/%s/", run_id)
    logger.info("═══════════════════════════════════════════════════════")

    logger.info("\nPerspectives found:")
    for p in perspectives:
        logger.info(
            "  %-30s  case_id=%-20s  activity_tables=%d  confidence=%.2f",
            p["label"], p["case_id_column"], p["activity_table_count"], p["confidence"],
        )

    return run_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Gottsberg Firebird onboarding pipeline")
    parser.add_argument("--no-llm", action="store_true", help="Skip LLM table descriptions")
    args = parser.parse_args()
    run(run_llm=not args.no_llm)
