"""
Preprocessing pipeline router.

Endpoints:
  POST /preprocessing/connect          — test DB connectivity
  POST /preprocessing/introspect       — schema introspection
  POST /preprocessing/infer-relationships
  POST /preprocessing/describe-tables
  POST /preprocessing/generate-recipes
  POST /preprocessing/generate-bi-metadata
  POST /preprocessing/detect-perspectives
  POST /preprocessing/run-all          — run full pipeline
  GET  /preprocessing/artifacts        — list past runs
  GET  /preprocessing/artifacts/{run_id}/{filename}  — retrieve artifact
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from pathlib import Path

from app.db import artifacts as art
from app.db import descriptions as desc_mod
from app.db import perspectives as persp_mod
from app.db import recipes as rec_mod
from app.db import relationships as rel_mod
from app.db import schema as schema_mod
from app.db.connection import get_connection, test_connection
from app.db.models import (
    DBConnectRequest,
    DBConnectResponse,
    PreprocessingRunRequest,
    PreprocessingRunStatus,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/preprocessing", tags=["preprocessing"])


# ─── Helper: build DSN kwargs from request (falls back to env) ────────────────

def _dsn_kwargs(req: Optional["_DSNMixin"] = None) -> dict:
    return {
        "host": req.db_host if req and req.db_host else None,
        "port": req.db_port if req and req.db_port else None,
        "db_name": req.db_name if req and req.db_name else None,
        "user": req.db_user if req and req.db_user else None,
        "password": req.db_password if req and req.db_password else None,
        "engine": getattr(req, "db_engine", None),
        "fb_container": getattr(req, "fb_container", None),
    }


# ─── Request models (thin wrappers that include optional DB creds) ─────────────

class _DSNMixin(BaseModel):
    db_host: Optional[str] = None
    db_port: Optional[int] = None
    db_name: Optional[str] = None
    db_user: Optional[str] = None
    db_password: Optional[str] = None
    db_engine: str = "postgres"          # "postgres" | "firebird"
    fb_container: Optional[str] = None   # Docker container name for Firebird


class IntrospectRequest(_DSNMixin):
    skip_empty_tables: bool = True


class RelationshipsRequest(_DSNMixin):
    run_id: Optional[str] = None          # use a previous introspect run
    mode: str = "inferred"                # "declared_only" | "inferred" | "validated"
    min_similarity: float = 0.84


class DescribeRequest(_DSNMixin):
    run_id: Optional[str] = None
    ollama_model: Optional[str] = None
    limit: int = 0                        # 0 = all tables


class RecipesRequest(BaseModel):
    run_id: Optional[str] = None          # uses latest introspect + describe artifacts


class BIMetadataRequest(BaseModel):
    run_id: Optional[str] = None


class PerspectivesRequest(BaseModel):
    run_id: Optional[str] = None     # uses existing introspect + descriptions artifacts
    min_coverage: int = 3            # minimum tables a column must appear in


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/connect", response_model=DBConnectResponse)
def test_db_connection(req: DBConnectRequest):
    """Test that a DB is reachable with the provided credentials (Postgres or Firebird)."""
    success, msg = test_connection(
        host=req.host,
        port=req.port,
        db_name=req.db_name,
        user=req.user,
        password=req.password,
        engine=req.db_engine,
        fb_container=req.fb_container,
    )
    if success:
        return DBConnectResponse(success=True, message="Connected", server_version=msg)
    raise HTTPException(status_code=400, detail=f"Connection failed: {msg}")


@router.post("/introspect")
def introspect(req: IntrospectRequest):
    """
    Introspect the PostgreSQL schema and save the result as an artifact.
    Returns the run_id and table list.
    """
    try:
        conn = get_connection(**_dsn_kwargs(req))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"DB connection failed: {exc}") from exc

    try:
        tables = schema_mod.introspect_schema(
            conn, skip_empty_tables=req.skip_empty_tables
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Introspection failed: {exc}") from exc
    finally:
        conn.close()

    run_id = art.new_run_id()
    artifact_path = art.save_artifact(run_id, "introspect.json", tables)
    logger.info("Introspection saved: run_id=%s path=%s", run_id, artifact_path)

    return {
        "run_id": run_id,
        "table_count": len(tables),
        "tables": tables,
        "artifact_path": artifact_path,
    }


@router.post("/infer-relationships")
def infer_relationships(req: RelationshipsRequest):
    """
    Infer foreign-key relationships.

    mode="declared_only" — only FK constraints already in PostgreSQL.
    mode="inferred"      — declared FKs + name-based + fuzzy matching (default).
    mode="validated"     — all of the above + data-level overlap validation.
    """
    if req.mode not in rel_mod.INFERENCE_MODES:
        raise HTTPException(
            status_code=400,
            detail=f"mode must be one of {rel_mod.INFERENCE_MODES}",
        )

    tables = _load_or_introspect(req, "introspect.json")

    conn = None
    if req.mode == "validated":
        try:
            conn = get_connection(**_dsn_kwargs(req))
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail=f"DB connection required for mode=validated: {exc}"
            ) from exc

    try:
        graph = rel_mod.infer_relationships(
            tables,
            mode=req.mode,
            conn=conn,
            min_similarity=req.min_similarity,
            max_distinct=int(os.getenv("VALIDATION_MAX_DISTINCT", "20000")),
            sample_rows=int(os.getenv("VALIDATION_SAMPLE_ROWS", "200000")),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Relationship inference failed: {exc}") from exc
    finally:
        if conn:
            conn.close()

    run_id = req.run_id or art.new_run_id()
    artifact_path = art.save_artifact(run_id, "relationships.json", graph)
    return {
        "run_id": run_id,
        "node_count": len(graph["nodes"]),
        "edge_count": len(graph["edges"]),
        "graph": graph,
        "artifact_path": artifact_path,
    }


@router.post("/describe-tables")
def describe_tables(req: DescribeRequest):
    """
    Generate LLM-powered plain-language descriptions for each table.
    Requires Ollama to be reachable (OLLAMA_HOST env var).
    """
    tables = _load_or_introspect(req, "introspect.json")
    if req.limit and req.limit > 0:
        tables = tables[: req.limit]

    try:
        descriptions = desc_mod.describe_tables(
            tables,
            model=req.ollama_model or None,
            ollama_base_url=None,  # reads from env
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Table description generation failed: {exc}"
        ) from exc

    run_id = req.run_id or art.new_run_id()
    artifact_path = art.save_artifact(run_id, "descriptions.json", descriptions)
    return {
        "run_id": run_id,
        "table_count": len(descriptions),
        "descriptions": descriptions,
        "artifact_path": artifact_path,
    }


@router.post("/generate-recipes")
def generate_recipes(req: RecipesRequest):
    """
    Generate event-log recipes (case_id, activity, timestamp mappings) for each table.
    Optionally uses LLM descriptions from a previous describe-tables run.
    """
    tables = _load_artifact_or_raise(req.run_id, "introspect.json")
    descriptions = _try_load_artifact(req.run_id, "descriptions.json")

    recipe_conn = get_connection()
    try:
        recipes = rec_mod.generate_event_log_recipes(tables, descriptions, conn=recipe_conn)
    finally:
        recipe_conn.close()
    run_id = req.run_id or art.new_run_id()
    artifact_path = art.save_artifact(run_id, "recipes.json", recipes)

    return {
        "run_id": run_id,
        "recipe_count": len(recipes),
        "recipes": recipes,
        "artifact_path": artifact_path,
    }


@router.post("/generate-bi-metadata")
def generate_bi_metadata(req: BIMetadataRequest):
    """
    Extract BI metadata: measures, dimensions, date columns.
    """
    tables = _load_artifact_or_raise(req.run_id, "introspect.json")
    descriptions = _try_load_artifact(req.run_id, "descriptions.json")

    bi = rec_mod.generate_bi_metadata(tables, descriptions)
    run_id = req.run_id or art.new_run_id()
    artifact_path = art.save_artifact(run_id, "bi_metadata.json", bi)

    return {
        "run_id": run_id,
        **bi,
        "artifact_path": artifact_path,
    }


@router.post("/detect-perspectives")
def detect_perspectives(req: PerspectivesRequest):
    """
    Detect candidate process perspectives (case_id columns + activity tables).
    Each perspective represents a different way to slice the data as an event log,
    e.g. by project, customer, vendor, or employee.
    """
    tables = _load_artifact_or_raise(req.run_id, "introspect.json")
    descriptions = _try_load_artifact(req.run_id, "descriptions.json")

    relationships = _try_load_artifact(req.run_id, "relationships.json")
    persp_conn = get_connection()
    try:
        perspectives = persp_mod.detect_perspectives(
            tables,
            descriptions,
            min_coverage=req.min_coverage,
            relationships=relationships,
            conn=persp_conn,
        )
    finally:
        persp_conn.close()
    run_id = req.run_id or art.new_run_id()
    artifact_path = art.save_artifact(run_id, "perspectives.json", perspectives)

    return {
        "run_id": run_id,
        "perspective_count": len(perspectives),
        "perspectives": perspectives,
        "artifact_path": artifact_path,
    }


@router.post("/run-all")
def run_all(req: PreprocessingRunRequest):
    """
    Run the full preprocessing pipeline in sequence:
      1. introspect
      2. infer-relationships
      3. describe-tables
      4. generate-recipes
      5. generate-bi-metadata
      6. detect-perspectives

    All artifacts saved under the same run_id.
    """
    run_id = art.new_run_id()
    steps_completed: List[str] = []
    error: Optional[str] = None

    is_firebird = (req.db_engine or "postgres").lower() == "firebird"

    dsn = {
        "host": req.db_host,
        "port": req.db_port,
        "db_name": req.db_name,
        "user": req.db_user,
        "password": req.db_password,
        "engine": req.db_engine,
        "fb_container": req.fb_container,
    }

    try:
        # Step 1: Introspect
        logger.info("[%s] Step 1: Introspecting schema (engine=%s)...", run_id, req.db_engine)
        conn = get_connection(**dsn)
        tables = schema_mod.introspect_schema(conn)
        conn.close()
        art.save_artifact(run_id, "introspect.json", tables)
        steps_completed.append("introspect")

        # Step 2: Relationship inference
        # For Firebird use declared_only (no pg_catalog available); validated mode
        # requires a live cursor which Firebird's subprocess connection doesn't support.
        if req.run_relationship_inference:
            rel_mode = "declared_only" if is_firebird else req.relationship_mode
            logger.info("[%s] Step 2: Inferring relationships (mode=%s)...", run_id, rel_mode)
            rel_conn = None
            if rel_mode == "validated" and not is_firebird:
                rel_conn = get_connection(**dsn)
            try:
                graph = rel_mod.infer_relationships(tables, mode=rel_mode, conn=rel_conn)
            finally:
                if rel_conn:
                    rel_conn.close()
            art.save_artifact(run_id, "relationships.json", graph)
            steps_completed.append("infer_relationships")

        # Step 3: Table descriptions (LLM)
        descriptions: List[Dict[str, Any]] = []
        if req.run_table_descriptions:
            logger.info("[%s] Step 3: Generating table descriptions...", run_id)
            descriptions = desc_mod.describe_tables(
                tables, model=req.ollama_model or None
            )
            art.save_artifact(run_id, "descriptions.json", descriptions)
            steps_completed.append("describe_tables")

        # Step 4: Event-log recipes
        # Firebird: skip data-level validation (conn=None) — FirebirdConnection
        # doesn't support general SQL cursors; heuristics-only is sufficient.
        if req.run_recipes:
            logger.info("[%s] Step 4: Generating event-log recipes...", run_id)
            recipe_conn = None if is_firebird else get_connection(**dsn)
            try:
                recipes = rec_mod.generate_event_log_recipes(
                    tables, descriptions or None, conn=recipe_conn
                )
            finally:
                if recipe_conn:
                    recipe_conn.close()
            art.save_artifact(run_id, "recipes.json", recipes)
            steps_completed.append("generate_recipes")

        # Step 5: BI metadata
        if req.run_bi_metadata:
            logger.info("[%s] Step 5: Generating BI metadata...", run_id)
            bi = rec_mod.generate_bi_metadata(tables, descriptions or None)
            art.save_artifact(run_id, "bi_metadata.json", bi)
            steps_completed.append("generate_bi_metadata")

        # Step 6: Process perspectives
        # Firebird: skip data-level fill-ratio validation (conn=None).
        logger.info("[%s] Step 6: Detecting process perspectives...", run_id)
        relationships_art = _try_load_artifact(run_id, "relationships.json")
        persp_conn = None if is_firebird else get_connection(**dsn)
        try:
            perspectives = persp_mod.detect_perspectives(
                tables,
                descriptions or None,
                relationships=relationships_art,
                conn=persp_conn,
            )
        finally:
            if persp_conn:
                persp_conn.close()
        art.save_artifact(run_id, "perspectives.json", perspectives)
        steps_completed.append("detect_perspectives")

    except Exception as exc:
        error = str(exc)
        logger.error("[%s] Pipeline error: %s", run_id, exc)

    artifact_dir = str((Path(art._ARTIFACTS_DIR) / run_id).resolve())
    return PreprocessingRunStatus(
        run_id=run_id,
        status="completed" if error is None else "failed",
        steps_completed=steps_completed,
        artifact_dir=artifact_dir,
        error=error,
    )


@router.get("/artifacts")
def list_artifacts():
    """List all past preprocessing runs."""
    return {"runs": art.list_runs()}


@router.get("/artifacts/{run_id}/{filename}")
def get_artifact(run_id: str, filename: str):
    """Retrieve a specific artifact file from a past run."""
    try:
        data = art.load_artifact(run_id, filename)
        return JSONResponse(content=data)
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Artifact '{filename}' not found for run '{run_id}'",
        )


# ─── Internal helpers ─────────────────────────────────────────────────────────

def _load_or_introspect(req: _DSNMixin, filename: str) -> List[Dict[str, Any]]:
    """Load tables from a run artifact, or raise if run_id not set."""
    run_id = getattr(req, "run_id", None)
    if run_id:
        return _load_artifact_or_raise(run_id, filename)
    # Fallback: load latest artifact of this filename
    data = art.latest_artifact(filename)
    if data is not None:
        return data
    raise HTTPException(
        status_code=400,
        detail=(
            "No run_id provided and no previous introspect artifact found. "
            "Run POST /preprocessing/introspect first."
        ),
    )


def _load_artifact_or_raise(run_id: Optional[str], filename: str) -> Any:
    if not run_id:
        data = art.latest_artifact(filename)
        if data is not None:
            return data
        raise HTTPException(
            status_code=400,
            detail=f"No run_id provided and no '{filename}' artifact found.",
        )
    try:
        return art.load_artifact(run_id, filename)
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Artifact '{filename}' not found for run_id='{run_id}'",
        )


def _try_load_artifact(run_id: Optional[str], filename: str) -> Optional[Any]:
    """Load artifact if it exists; return None if not found (non-fatal)."""
    try:
        return _load_artifact_or_raise(run_id, filename)
    except HTTPException:
        return None
