"""
Integration test for the preprocessing pipeline logic (no running FastAPI needed).
Tests the full pipeline: introspect → relationships → recipes → BI metadata → artifacts.
"""
import json
import os
import sys
import types

# ─── Bootstrap: patch missing dependencies before imports ─────────────────────

# Patch dotenv
dotenv_mod = types.ModuleType("dotenv")
dotenv_mod.load_dotenv = lambda *a, **k: None
sys.modules["dotenv"] = dotenv_mod

# Set DB connection from env (or use hardcoded defaults for CI)
os.environ.setdefault("DB_HOST", "141.79.71.206")
os.environ.setdefault("DB_PORT", "5433")
os.environ.setdefault("DB_NAME", "kotyza")
os.environ.setdefault("DB_USER", "dsen1")
os.environ.setdefault("DB_PASSWORD", "DsEn1_dev_KINCHI")
os.environ.setdefault("ARTIFACTS_DIR", "./artifacts/test")

_FASTAPI_DIR = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.abspath(_FASTAPI_DIR))

from app.db.artifacts import list_runs, load_artifact, new_run_id, save_artifact
from app.db.connection import get_connection, test_connection
from app.db.recipes import generate_bi_metadata, generate_event_log_recipes
from app.db.relationships import infer_relationships
from app.db.schema import introspect_schema


def test_connection_ok():
    ok, msg = test_connection()
    assert ok, f"DB connection failed: {msg}"
    print(f"  DB version: {msg[:60]}")


def test_introspect():
    conn = get_connection()
    tables = introspect_schema(conn, skip_empty_tables=True)
    conn.close()
    assert len(tables) > 0, "No tables returned"
    t = tables[0]
    assert "schema" in t
    assert "table" in t
    assert "columns_meta" in t
    assert "primary_key" in t
    print(f"  Tables: {len(tables)} non-empty")
    return tables


def test_relationships(tables):
    graph = infer_relationships(tables[:30])
    assert "nodes" in graph
    assert "edges" in graph
    assert len(graph["edges"]) > 0, "No relationship edges found"
    print(f"  Edges: {len(graph['edges'])}")
    return graph


def test_recipes(tables):
    recipes = generate_event_log_recipes(tables[:30])
    assert isinstance(recipes, list)
    if recipes:
        r = recipes[0]
        assert "table" in r
        assert "case_id_column" in r
        assert "timestamp_column" in r
        assert "confidence" in r
        assert 0 <= r["confidence"] <= 1
    print(f"  Recipes: {len(recipes)}")
    return recipes


def test_bi_metadata(tables):
    bi = generate_bi_metadata(tables[:30])
    assert "measures" in bi
    assert "dimensions" in bi
    assert "date_columns" in bi
    print(f"  Measures: {len(bi['measures'])}  Dimensions: {len(bi['dimensions'])}  Dates: {len(bi['date_columns'])}")
    return bi


def test_artifacts(tables, graph, recipes, bi):
    run_id = new_run_id()
    save_artifact(run_id, "introspect.json", tables)
    save_artifact(run_id, "relationships.json", graph)
    save_artifact(run_id, "recipes.json", recipes)
    save_artifact(run_id, "bi_metadata.json", bi)

    loaded = load_artifact(run_id, "introspect.json")
    assert len(loaded) == len(tables)

    runs = list_runs()
    assert any(r["run_id"] == run_id for r in runs)
    print(f"  Artifact run_id: {run_id}")


if __name__ == "__main__":
    print("Test 1: DB connection")
    test_connection_ok()
    print("  PASS")

    print("Test 2: Schema introspection")
    tables = test_introspect()
    print("  PASS")

    print("Test 3: Relationship inference")
    graph = test_relationships(tables)
    print("  PASS")

    print("Test 4: Event-log recipes")
    recipes = test_recipes(tables)
    print("  PASS")

    print("Test 5: BI metadata")
    bi = test_bi_metadata(tables)
    print("  PASS")

    print("Test 6: Artifact persistence")
    test_artifacts(tables, graph, recipes, bi)
    print("  PASS")

    print()
    print("All integration tests PASSED")
