"""
FastMCP server — exposes preprocessing + query tools to the LLM.

Mount this into the FastAPI app via app.mount("/mcp", mcp_app).
Or run standalone:  python -m server_mcp.server

Tools exposed:
  schema_introspect         — run schema introspection, return table list
  relationship_infer        — infer FK relationships from latest introspect
  table_describe            — generate LLM table descriptions
  generate_eventlog_recipes — generate PM event-log recipe suggestions
  execute_sql_safe          — read-only SQL execution (SELECT only)
  process_mining_discover   — DFG / Heuristics discovery from an event log
  compute_bi_metrics        — aggregate BI metrics from a SQL query

All DB credentials are read from env vars (DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD).
All Ollama settings from OLLAMA_HOST, OLLAMA_MODEL.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

load_dotenv()

# ─── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("server_mcp")

# ─── Path setup (allow imports from server_fastapi/app) ───────────────────────

_ROOT = Path(__file__).resolve().parents[1]
_FASTAPI_DIR = _ROOT / "server_fastapi"
if str(_FASTAPI_DIR) not in sys.path:
    sys.path.insert(0, str(_FASTAPI_DIR))

from app.db.artifacts import latest_artifact, list_runs, new_run_id, save_artifact
from app.db.connection import get_connection
from app.db.descriptions import describe_tables
from app.db.recipes import generate_bi_metadata, generate_event_log_recipes
from app.db.relationships import infer_relationships
from app.db.schema import introspect_schema

# ─── FastMCP bootstrap ────────────────────────────────────────────────────────

try:
    from fastmcp import FastMCP
    _HAS_FASTMCP = True
except ImportError:
    _HAS_FASTMCP = False
    logger.warning(
        "fastmcp not installed — MCP server unavailable. "
        "Install with: pip install fastmcp"
    )


# Build MCP server only if fastmcp is available
if _HAS_FASTMCP:
    mcp = FastMCP("kinchi-pm-bi")

    # ── Tool 1: schema_introspect ──────────────────────────────────────────────

    @mcp.tool()
    def schema_introspect(skip_empty_tables: bool = True) -> Dict[str, Any]:
        """
        Introspect the connected PostgreSQL database schema.
        Returns the list of tables with columns, PKs, FKs, and a sample row.
        Also saves the result as an artifact for later tools to use.
        """
        conn = get_connection()
        try:
            tables = introspect_schema(conn, skip_empty_tables=skip_empty_tables)
        finally:
            conn.close()

        run_id = new_run_id()
        save_artifact(run_id, "introspect.json", tables)
        return {
            "run_id": run_id,
            "table_count": len(tables),
            "tables_summary": [
                {
                    "table": f"{t['schema']}.{t['table']}",
                    "rows": t["row_count"],
                    "columns": t["columns"][:10],
                    "primary_key": t["primary_key"],
                }
                for t in tables
            ],
        }

    # ── Tool 2: relationship_infer ─────────────────────────────────────────────

    @mcp.tool()
    def relationship_infer(
        run_id: Optional[str] = None,
        validate_data: bool = False,
        min_similarity: float = 0.84,
    ) -> Dict[str, Any]:
        """
        Infer foreign-key relationships between tables using name-matching,
        pattern-matching, and optionally data-level overlap validation.
        Requires a prior schema_introspect call (uses latest artifact by default).
        """
        tables = latest_artifact("introspect.json") if not run_id else _load_run(run_id, "introspect.json")
        if tables is None:
            return {"error": "No introspect.json artifact found. Run schema_introspect first."}

        conn = get_connection() if validate_data else None
        try:
            graph = infer_relationships(
                tables,
                validate_data=validate_data,
                conn=conn,
                min_similarity=min_similarity,
            )
        finally:
            if conn:
                conn.close()

        out_run_id = run_id or new_run_id()
        save_artifact(out_run_id, "relationships.json", graph)
        return {
            "run_id": out_run_id,
            "node_count": len(graph["nodes"]),
            "edge_count": len(graph["edges"]),
            "high_confidence_edges": [
                {
                    "from": f"{e['from_table']}.{e['from_column']}",
                    "to": f"{e['to_table']}.{e['to_column']}",
                    "type": e["type"],
                    "confidence": e["confidence"],
                }
                for e in graph["edges"]
                if e["confidence"] >= 0.9
            ][:20],
        }

    # ── Tool 3: table_describe ─────────────────────────────────────────────────

    @mcp.tool()
    def table_describe(
        table_names: Optional[List[str]] = None,
        run_id: Optional[str] = None,
        ollama_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Generate LLM-powered plain-language descriptions for database tables.
        If table_names is provided, only those tables are described.
        Uses Ollama (OLLAMA_HOST, OLLAMA_MODEL env vars).
        """
        tables = latest_artifact("introspect.json") if not run_id else _load_run(run_id, "introspect.json")
        if tables is None:
            return {"error": "No introspect.json artifact found. Run schema_introspect first."}

        if table_names:
            tables = [
                t for t in tables
                if f"{t['schema']}.{t['table']}" in table_names or t["table"] in table_names
            ]

        descriptions = describe_tables(tables, model=ollama_model)
        out_run_id = run_id or new_run_id()
        save_artifact(out_run_id, "descriptions.json", descriptions)
        return {
            "run_id": out_run_id,
            "table_count": len(descriptions),
            "descriptions": [
                {
                    "table": d.get("_table"),
                    "purpose": d.get("table_purpose", ""),
                    "entity": d.get("business_entity", ""),
                    "confidence": d.get("confidence", 0),
                }
                for d in descriptions
                if not d.get("error")
            ],
        }

    # ── Tool 4: generate_eventlog_recipes ─────────────────────────────────────

    @mcp.tool()
    def generate_eventlog_recipes(run_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Generate event-log recipe suggestions for process mining.
        Returns (case_id, activity, timestamp) mappings per table.
        Uses LLM descriptions if available.
        """
        tables = latest_artifact("introspect.json") if not run_id else _load_run(run_id, "introspect.json")
        if tables is None:
            return {"error": "No introspect.json artifact found. Run schema_introspect first."}

        descriptions = latest_artifact("descriptions.json") if not run_id else _try_load_run(run_id, "descriptions.json")
        recipes = generate_event_log_recipes(tables, descriptions)
        out_run_id = run_id or new_run_id()
        save_artifact(out_run_id, "recipes.json", recipes)
        return {
            "run_id": out_run_id,
            "recipe_count": len(recipes),
            "recipes": recipes,
        }

    # ── Tool 5: execute_sql_safe ───────────────────────────────────────────────

    @mcp.tool()
    def execute_sql_safe(
        sql: str,
        max_rows: int = 500,
    ) -> Dict[str, Any]:
        """
        Execute a read-only SQL SELECT query against the connected database.
        Raises an error if the query is not a SELECT statement.
        Returns up to max_rows rows as a list of dicts.
        """
        # Guard: only allow SELECT statements
        cleaned = sql.strip().lstrip(";").strip()
        if not re.match(r"^\s*SELECT\b", cleaned, re.IGNORECASE):
            return {
                "error": "Only SELECT statements are allowed. Write operations are blocked.",
                "sql": sql,
            }

        # Block dangerous patterns even in subqueries
        forbidden = re.compile(
            r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY|SET\s+ROLE|pg_exec)\b",
            re.IGNORECASE,
        )
        if forbidden.search(cleaned):
            return {"error": "Forbidden keyword detected in SQL.", "sql": sql}

        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(f"SET LOCAL statement_timeout = '30s'")
            cur.execute(cleaned)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(max_rows)
            cur.close()
            return {
                "columns": cols,
                "row_count": len(rows),
                "rows": [dict(zip(cols, [str(v) if v is not None else None for v in r])) for r in rows],
            }
        except Exception as exc:
            return {"error": str(exc), "sql": sql}
        finally:
            conn.close()

    # ── Tool 6: process_mining_discover ───────────────────────────────────────

    @mcp.tool()
    def process_mining_discover(
        sql: str,
        case_id_col: str,
        activity_col: str,
        timestamp_col: str,
        algorithm: str = "dfg",
        max_rows: int = 50000,
    ) -> Dict[str, Any]:
        """
        Run process mining discovery on a SQL-derived event log.
        Algorithms: 'dfg' (directly-follows graph), 'heuristics'.
        Returns a JSON-serializable graph for visualization.

        sql: SELECT query that returns (case_id, activity, timestamp, ...) columns.
        """
        # First fetch the event log via safe SQL
        result = execute_sql_safe(sql, max_rows=max_rows)
        if "error" in result:
            return result

        try:
            import pandas as pd
            import pm4py

            rows = result["rows"]
            if not rows:
                return {"error": "No rows returned from query."}

            df = pd.DataFrame(rows)
            if case_id_col not in df.columns:
                return {"error": f"Column '{case_id_col}' not found. Available: {list(df.columns)}"}
            if activity_col not in df.columns:
                return {"error": f"Column '{activity_col}' not found. Available: {list(df.columns)}"}
            if timestamp_col not in df.columns:
                return {"error": f"Column '{timestamp_col}' not found. Available: {list(df.columns)}"}

            df[timestamp_col] = pd.to_datetime(df[timestamp_col], utc=True, errors="coerce")
            df = df.dropna(subset=[timestamp_col])

            log = pm4py.format_dataframe(
                df,
                case_id=case_id_col,
                activity_key=activity_col,
                timestamp_key=timestamp_col,
            )

            if algorithm == "dfg":
                dfg, sa, ea = pm4py.discover_dfg(log)
                nodes = list(set(k for pair in dfg for k in pair) | set(sa) | set(ea))
                edges = [
                    {"from": a, "to": b, "frequency": int(freq)}
                    for (a, b), freq in dfg.items()
                ]
                return {
                    "algorithm": "dfg",
                    "node_count": len(nodes),
                    "edge_count": len(edges),
                    "start_activities": dict(sa),
                    "end_activities": dict(ea),
                    "edges": sorted(edges, key=lambda x: -x["frequency"])[:50],
                    "visualization_spec": {
                        "type": "dfg",
                        "title": "Directly-Follows Graph",
                        "nodes": nodes,
                        "edges": edges[:50],
                    },
                }

            elif algorithm == "heuristics":
                from pm4py.algo.discovery.heuristics import algorithm as heuristics_miner
                event_log = pm4py.convert_to_event_log(log)
                heu_net = heuristics_miner.apply_heu(event_log)
                transitions = []
                for n in heu_net.nodes:
                    for succ, dep in n.succ_rels.items():
                        transitions.append({
                            "from": str(n),
                            "to": str(succ),
                            "dependency": round(float(dep), 3),
                        })
                return {
                    "algorithm": "heuristics",
                    "transitions": sorted(transitions, key=lambda x: -x["dependency"])[:50],
                    "visualization_spec": {
                        "type": "heuristics_net",
                        "title": "Heuristics Net",
                        "transitions": transitions[:50],
                    },
                }
            else:
                return {"error": f"Unknown algorithm '{algorithm}'. Use 'dfg' or 'heuristics'."}

        except ImportError:
            return {"error": "pm4py is not installed in this environment."}
        except Exception as exc:
            return {"error": str(exc)}

    # ── Tool 7: compute_bi_metrics ─────────────────────────────────────────────

    @mcp.tool()
    def compute_bi_metrics(
        sql: str,
        group_by: Optional[str] = None,
        max_rows: int = 1000,
    ) -> Dict[str, Any]:
        """
        Execute a SQL query and return BI-formatted results with aggregation summary.
        Automatically detects numeric columns as measures and string columns as dimensions.
        Returns both raw data and a visualization spec for the frontend.

        sql: A SELECT query that computes aggregated metrics.
        group_by: Optional column name to group the results by (for chart x-axis).
        """
        result = execute_sql_safe(sql, max_rows=max_rows)
        if "error" in result:
            return result

        columns = result["columns"]
        rows = result["rows"]

        # Classify columns
        measures = []
        dimensions = []
        if rows:
            sample = rows[0]
            for col in columns:
                val = sample.get(col)
                try:
                    float(val)
                    measures.append(col)
                except (TypeError, ValueError):
                    dimensions.append(col)

        # Build visualization spec
        x_col = group_by or (dimensions[0] if dimensions else columns[0] if columns else None)
        y_cols = measures[:3] if measures else []

        viz_spec = None
        if x_col and y_cols:
            viz_spec = {
                "type": "bar",
                "title": "BI Metrics",
                "x": x_col,
                "y": y_cols[0] if len(y_cols) == 1 else y_cols,
                "series": y_cols,
                "data": rows[:100],
            }

        return {
            "columns": columns,
            "row_count": len(rows),
            "measures": measures,
            "dimensions": dimensions,
            "rows": rows[:100],
            "visualization_spec": viz_spec,
        }

    # ── ASGI app for mounting on FastAPI ───────────────────────────────────────

    def get_mcp_asgi_app():
        """Return the ASGI app to mount on FastAPI under /mcp."""
        return mcp.get_asgi_app()


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _load_run(run_id: str, filename: str) -> Optional[Any]:
    from app.db.artifacts import load_artifact
    try:
        return load_artifact(run_id, filename)
    except FileNotFoundError:
        return None


def _try_load_run(run_id: str, filename: str) -> Optional[Any]:
    return _load_run(run_id, filename)


# ─── Standalone entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    if not _HAS_FASTMCP:
        print("ERROR: fastmcp not installed. Run: pip install fastmcp")
        sys.exit(1)
    import uvicorn
    port = int(os.getenv("MCP_PORT", "8001"))
    logger.info("Starting MCP server on port %d", port)
    uvicorn.run(mcp.get_asgi_app(), host="0.0.0.0", port=port)
