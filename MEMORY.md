# Project Memory: kinchi_pm_dbexplore

## Project Goal
Process Mining + BI platform. FastAPI backend + React/MUI frontend.
LLM: Ollama (Docker) with model `gpt-oss:20b` / `gpt-oss:120b`.
DB: PostgreSQL 16.11 at `141.79.71.206:5433/kotyza` (ERP database, German table names).

## Architecture

### Key directories
- `server_fastapi/app/main.py` — main FastAPI app (~950 lines, monolithic)
- `server_fastapi/app/db/` — NEW: DB connection, schema introspection, relationships, descriptions, recipes, BI metadata, artifacts
- `server_fastapi/app/routers/` — NEW: `preprocessing.py` (pipeline API), `chat_v2.py` (structured chatbot)
- `server_mcp/server.py` — NEW: FastMCP server (7 tools)
- `server_fastapi/artifacts/` — NEW: versioned run artifacts (run_id = timestamp)
- `scripts/` — standalone CLI tools (pg8000, hardcoded credentials)
- `db_meta/` — pre-generated artifacts from standalone scripts

### DB connection
- Production (FastAPI server): `psycopg2` (falls back to `pg8000`)
- Scripts env (`pm_project_cycle` conda): uses `pg8000`
- **`connection.py` auto-detects which is installed**
- Credentials via `.env` (see `.env.example`)

### Python environments
- `pm_project_cycle` conda env: has pg8000, psycopg3, SQLAlchemy, pandas, pm4py, requests
- `server_fastapi/requirements.txt`: psycopg2-binary, fastapi, pm4py, langchain, chromadb, fastmcp

## Implemented (all tested)

### M1: DB Connection + Schema Introspection
- `app/db/connection.py` — psycopg2/pg8000 auto-detect, reads `.env`
- `app/db/schema.py` — full PG schema introspection (columns, PKs, FKs, indexes, sample rows)
- `app/db/models.py` — all Pydantic models for API contracts
- `app/db/artifacts.py` — versioned artifact save/load under `artifacts/{run_id}/`
- `POST /preprocessing/connect` — test DB connection
- `POST /preprocessing/introspect` — save introspect.json artifact

### M2: Full Preprocessing Pipeline
- `app/db/relationships.py` — 4-technique FK inference (declared, name-match, pattern, data-validation)
- `app/db/descriptions.py` — Ollama LLM table descriptions
- `app/db/recipes.py` — event-log recipe heuristics + BI metadata extraction
- Endpoints: `/preprocessing/infer-relationships`, `/preprocessing/describe-tables`,
  `/preprocessing/generate-recipes`, `/preprocessing/generate-bi-metadata`, `/preprocessing/run-all`
- `GET /preprocessing/artifacts` — list runs; `GET /preprocessing/artifacts/{run_id}/{file}` — retrieve

### M3: FastMCP Server
- `server_mcp/server.py` — 7 tools:
  - `schema_introspect`, `relationship_infer`, `table_describe`, `generate_eventlog_recipes`
  - `execute_sql_safe` (SELECT-only guard + forbidden keyword check)
  - `process_mining_discover` (DFG + heuristics via pm4py)
  - `compute_bi_metrics` (BI aggregation + viz spec)
- Mounted on FastAPI at `/mcp` if `fastmcp` is installed
- Standalone: `python -m server_mcp.server` on port 8001

### M4: Structured Chatbot Output
- `app/routers/chat_v2.py`
- `POST /chat/v2` — returns `{type, content, data, visualization_spec}`
- `GET /chat/v2/context` — returns injected DB context
- Response types: text | table | list | visualization | mixed
- Viz spec: `{type: "bar"|"line"|"pie"|"table", title, x, y, series, data}`
- Injects latest artifacts (descriptions, relationships, recipes, BI) as context
- Old `/chat` endpoint unchanged (backward compatible)

## Test results (2026-03-05)
- 119 non-empty tables, 469 relationship edges inferred, 10 PM recipes, 392 BI measures
- All unit + integration tests pass
- Example curl commands: `server_fastapi/EXAMPLE_CURL.md`
- Test files: `server_fastapi/tests/test_preprocessing_pipeline.py`, `test_chat_v2_parsing.py`

## Important schema notes
- DB has 232 tables total, 119 non-empty (German ERP names: Projekt, Rechnung, Personal, etc.)
- Zero declared FK constraints — all relationships are inferred
- Key tables for PM: `zeiterfassung` (time tracking), `kd` (customers), `rgausgang` (invoices), `Personal`
- PM model in `main.py` uses `offer→project→work→invoice→paid` flow from CSV files

## Next steps (not yet implemented)
- Remaining: wire descriptions artifact into RAG (replace/augment Chroma with DB descriptions)
- Add `/preprocessing/run-all` with `run_table_descriptions=true` end-to-end test
- Add relationship data-level validation endpoint test
- Frontend: consume `/chat/v2` structured responses and render viz specs
