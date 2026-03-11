"""
Integration test for the preprocessing pipeline logic (no running FastAPI needed).
Tests the full pipeline: introspect → relationships → descriptions → recipes → BI metadata → artifacts.
"""
import json
import os
import sys
import time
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
os.environ.setdefault("OLLAMA_HOST", "http://localhost:1143")
# gpt-oss:20b reliably returns bare JSON on this server
os.environ.setdefault("OLLAMA_MODEL", "gpt-oss:20b")

_FASTAPI_DIR = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.abspath(_FASTAPI_DIR))

from app.db.artifacts import list_runs, load_artifact, new_run_id, save_artifact
from app.db.connection import get_connection, test_connection
from app.db.descriptions import describe_tables
from app.db.perspectives import detect_perspectives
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
    # mode="validated" requires a live connection
    conn = get_connection()
    try:
        graph = infer_relationships(tables, mode="validated", conn=conn)
    finally:
        conn.close()
    assert "nodes" in graph
    assert "edges" in graph
    assert len(graph["edges"]) > 0, "No relationship edges found"
    print(f"  Edges: {len(graph['edges'])}")
    return graph


def _warmup_ollama(base_url: str, model: str, timeout: int = 120) -> None:
    """Send a minimal request so the model is loaded before the real test calls."""
    import requests
    t0 = time.time()
    print(f"  [warmup] POST {base_url}/api/generate  model={model}  timeout={timeout}s")
    try:
        r = requests.post(
            base_url.rstrip("/") + "/api/generate",
            json={"model": model, "prompt": "Reply with: ready", "stream": False,
                  "keep_alive": "10m", "options": {"temperature": 0}},
            timeout=timeout,
        )
        elapsed = time.time() - t0
        print(f"  [warmup] HTTP {r.status_code} in {elapsed:.1f}s — response: {r.text[:120]!r}")
    except requests.exceptions.Timeout:
        elapsed = time.time() - t0
        print(f"  [warmup] TIMED OUT after {elapsed:.1f}s — model is loading on CPU (no GPU)")
    except Exception as exc:
        elapsed = time.time() - t0
        print(f"  [warmup] ERROR after {elapsed:.1f}s: {exc}")


def test_descriptions(tables):
    model    = os.environ["OLLAMA_MODEL"]
    base_url = os.environ["OLLAMA_HOST"]

    # Load the model into memory before timed test calls
    print(f"  Warming up {model} ...")
    _warmup_ollama(base_url, model, timeout=180)

    # Use 3 key ERP tables; fall back to first 3 if not present
    # table_map = {t["table"]: t for t in tables}
    # priority = ["zeiterfassung", "kd", "rgausgang"]
    # chosen = [table_map[n] for n in priority if n in table_map]
    # if len(chosen) < 3:
    #     for t in tables:
    #         if t not in chosen:
    #             chosen.append(t)
    #         if len(chosen) == 3:
    #             break

    # Describe ALL tables
    chosen = tables
    print(f"  Describing {len(chosen)} tables ...")

    descriptions = describe_tables(
        chosen,
        model=model,
        ollama_base_url=base_url,
        temperature=0.2,
        timeout=600,
    )

    assert len(descriptions) == len(chosen), "Description count mismatch"

    errors = [d for d in descriptions if "error" in d]
    successes = [d for d in descriptions if "error" not in d]

    # Allow up to 10% failure rate for transient LLM issues
    min_success = max(1, int(len(chosen) * 0.90))
    assert len(successes) >= min_success, (
        f"Too many description failures ({len(errors)}/{len(chosen)})"
    )

    for d in successes:
        assert "_table" in d,          f"Missing _table in {d}"
        assert "table_purpose" in d,   f"Missing table_purpose in {d['_table']}"
        assert "business_entity" in d, f"Missing business_entity in {d['_table']}"
        assert "key_columns" in d,     f"Missing key_columns in {d['_table']}"
        assert "time_columns" in d,    f"Missing time_columns in {d['_table']}"
        assert isinstance(d["confidence"], (int, float)), f"confidence not numeric in {d['_table']}"
        assert 0.0 <= d["confidence"] <= 1.0, f"confidence out of range in {d['_table']}"

    for d in descriptions:
        status = "OK " if "error" not in d else "ERR"
        summary = d.get("table_purpose", d.get("error", ""))[:70]
        print(f"    [{status}] {d['_table']}: {summary}")

    print(f"  Described: {len(successes)}/{len(chosen)} succeeded")
    return descriptions


def test_recipes(tables, descriptions):
    recipes = generate_event_log_recipes(tables, descriptions)
    assert isinstance(recipes, list)
    if recipes:
        r = recipes[0]
        assert "table" in r
        assert "case_id_column" in r
        assert "timestamp_column" in r
        assert "confidence" in r
        assert 0 <= r["confidence"] <= 1
    llm_enriched = sum(1 for r in recipes if any("LLM" in n for n in r.get("notes", [])))
    print(f"  Recipes: {len(recipes)}  (LLM-enriched: {llm_enriched})")
    return recipes


def test_bi_metadata(tables, descriptions):
    bi = generate_bi_metadata(tables, descriptions)
    assert "measures" in bi
    assert "dimensions" in bi
    assert "date_columns" in bi
    print(f"  Measures: {len(bi['measures'])}  Dimensions: {len(bi['dimensions'])}  Dates: {len(bi['date_columns'])}")
    return bi


def test_perspectives(tables, descriptions):
    perspectives = detect_perspectives(tables, descriptions)
    assert isinstance(perspectives, list), "Expected a list of perspectives"
    assert len(perspectives) > 0, "No perspectives detected — check column naming patterns"

    # Top perspective must have required fields
    top = perspectives[0]
    assert "perspective_id" in top
    assert "label" in top
    assert "case_id_column" in top
    assert "coverage" in top
    assert "activity_tables" in top
    assert top["coverage"] >= 3, "Top perspective has unexpectedly low coverage"

    # Each activity table must have events with activity + timestamp_column
    for at in top["activity_tables"][:3]:
        assert "table" in at
        assert "events" in at
        for ev in at["events"]:
            assert "activity" in ev
            assert "timestamp_column" in ev

    print(f"  Perspectives found: {len(perspectives)}")
    for p in perspectives[:5]:
        print(
            f"    [{p['perspective_id']:12s}] case_id={p['case_id_column']:20s} "
            f"coverage={p['coverage']:3d} tables  confidence={p['confidence']:.2f}"
        )
    return perspectives


def test_artifacts(tables, graph, descriptions, recipes, bi, perspectives):
    run_id = new_run_id()
    save_artifact(run_id, "introspect.json", tables)
    save_artifact(run_id, "relationships.json", graph)
    save_artifact(run_id, "descriptions.json", descriptions)
    save_artifact(run_id, "recipes.json", recipes)
    save_artifact(run_id, "bi_metadata.json", bi)
    save_artifact(run_id, "perspectives.json", perspectives)

    loaded = load_artifact(run_id, "introspect.json")
    assert len(loaded) == len(tables)

    loaded_desc = load_artifact(run_id, "descriptions.json")
    assert len(loaded_desc) == len(descriptions)

    runs = list_runs()
    assert any(r["run_id"] == run_id for r in runs)

    # Show what was written
    run_info = next(r for r in runs if r["run_id"] == run_id)
    print(f"  Artifact run_id: {run_id}")
    print(f"  Files saved: {sorted(run_info['files'])}")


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

    print("Test 4: LLM table descriptions (all tables)")
    descriptions = test_descriptions(tables)
    print("  PASS")

    print("Test 5: Event-log recipes")
    recipes = test_recipes(tables, descriptions)
    print("  PASS")

    print("Test 6: BI metadata")
    bi = test_bi_metadata(tables, descriptions)
    print("  PASS")

    print("Test 7: Process perspectives")
    perspectives = test_perspectives(tables, descriptions)
    print("  PASS")

    print("Test 8: Artifact persistence")
    test_artifacts(tables, graph, descriptions, recipes, bi, perspectives)
    print("  PASS")

    print()
    print("All integration tests PASSED")
