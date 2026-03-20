# Project Memory: kinchi_pm_dbexplore

Project context
- Goal: Build a platform for Process Mining + Business Intelligence (BI).
- Frontend: React + MUI (already implemented).
- Backend: FastAPI connected to PostgreSQL (existing code).
- LLM: Ollama (Docker) using gpt-oss for insights.

High-level requirements
1) Database onboarding + preprocessing for later LLM queries (BI + Process Mining)
   When a new PostgreSQL database is connected:
   - Introspect schema (tables, columns, data types, indexes, existing PK/FK constraints).
   - Because constraints may be missing/wrong, infer + validate relationships:
     - Use multiple techniques: name-based matching, ID-pattern matching, and data-level validation by sampling rows.
     - Produce a “relationship graph” with confidence scores and explainability (why matched).
   - Generate table descriptions in plain language (for RAG / LLM context), including:
     - what the table represents, primary entities, key columns, typical joins, timestamp-like columns.
   - Generate process mining “recipes” per table and/or per discovered process:
     - For each candidate event log recipe: (case_id, activity, timestamp) mapping, plus a suggested activity label field.
     - Also include support for “completed cases only” option if completion criteria can be inferred.
   - Generate BI metadata:
     - Measures (e.g., revenue, hours, count), dimensions (customer, project, product), date columns, aggregation hints.
   - Persist all preprocessing artifacts:
     - In PostgreSQL tables OR in a local folder under /artifacts (choose one consistent approach).
     - Include versioning (timestamped run_id), and ability to re-run / update incrementally.

2) MCP server via FastMCP integrated with existing FastAPI (server_fastapi folder)
   - Create a FastMCP server that exposes tools the chatbot/LLM can call:
     - schema_introspect
     - relationship_infer
     - table_describe
     - generate_eventlog_recipes
     - execute_sql_safe (read-only by default; guarded)
     - process_mining_discover (DFG / Heuristics Miner / BPMN if available)
     - compute_bi_metrics
   - Integrate MCP with the existing FastAPI backend:
     - Inspect current FastAPI routes and “chatbot” endpoints.
     - Replace/modify code to route tool calls through MCP where appropriate.
     - Keep backward compatibility where reasonable.
   - Use clean structure: /server_fastapi (FastAPI app) + /server_mcp (FastMCP server) or similar.

3) Chatbot formatting outputs: visualizations, tables, bullet points
   - When user asks for tables/bullets, return structured responses:
     - Markdown tables for tabular outputs.
     - Bullet/numbered lists for insights.
   - For visualizations requested by user:
     - Return a JSON spec (e.g., for frontend charts) OR a standard schema you define:
       { type: "bar|line|pie|..." , title, x, y, series, data: [...] }
     - The React UI should be able to render it consistently.
   - Ensure the system can answer:
     - BI questions (counts, revenue, conversion, negative margin projects, workload hours).
     - Process mining questions (dominant transitions, start/end activities, throughput time, variants).

Your operating rules (must follow)
- First: scan the repository structure and summarize key files/folders relevant to backend, DB access, chatbot, and ollama integration.
- Then: propose a concrete step-by-step plan (milestones) with an order that reduces risk.
- Then implement step-by-step with validation:
  - After each step, run the smallest possible test:
    - unit tests if present, otherwise add minimal tests
    - or run a small script / curl request / pytest for the touched area
  - Show commands you ran and the outputs (or summarize outputs if long).
- Make changes incrementally; do not refactor everything at once.
- Keep configuration via environment variables (.env) where appropriate.
- Add logging so long operations show progress (important for relationship inference and table descriptions).
- Use type hints and pydantic models for all API contracts.
- Use SQLAlchemy or asyncpg/psycopg consistently with what the project already uses (don’t introduce a new DB stack unless necessary).
- Security: default SQL execution tool must be read-only; write operations require an explicit flag and additional guard.
- Do NOT break the existing UI contract; if you change response formats, add adapters or versioned endpoints.

Implementation details to figure out from the repo
- How DB connection info is provided now (UI -> backend).
- Where chatbot endpoint lives, and how it calls Ollama now.
- Existing process mining code (pm4py usage) if any.
- Current data models, routers, services.

Deliverables (what you must produce)
- A working preprocessing pipeline that:
  - introspects schema,
  - infers relationships with confidence,
  - generates table descriptions,
  - generates event log recipes + BI metadata,
  - stores artifacts and can be re-run.
- A FastMCP server exposing tools above, integrated with FastAPI.
- A structured response format for the chatbot to return tables/bullets/visualization specs.
- Minimal tests and example curl calls or sample scripts to show it works end-to-end.

Now begin.
1) Inspect the repo and summarize what you found (tree + key files).
2) Provide your step-by-step plan with milestones and tests per milestone.
3) Start implementing milestone 1 and test it before moving on.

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

### M5: Docker + Startup fixes (2026-03-20)
- Fixed `OLLAMA_URL` to read from `OLLAMA_HOST` env var (was hardcoded `localhost:1143`)
- Added `OLLAMA_MODEL` env var; fixed `/generate` model name (`gpt-oss:20b` → env-driven)
- Fixed `/chat` blocking call: wrapped `ollama.chat()` in `asyncio.to_thread()`
- Created `.env` / `.env.example`; updated `docker-compose.yml` with `env_file: .env`
- Fixed `.gitignore` to track `.env.example`, ignore `.env`
- `imgs/` dir created at startup (was missing, glob was silently returning [])

### M6: Frontend wired to /chat/v2 with structured rendering (2026-03-20)
- `ChatbotBox.jsx` rewritten: calls `/chat/v2` (JSON POST, no SSE stream)
- `StructuredContent` component renders: markdown (marked.js), MUI Table, Plotly charts
- `vizSpecToPlotly()` converts `{type,x,y,series,data}` spec → Plotly traces
- Fixed `chat_v2.py` bug: `ollama.chat(host=...)` invalid kwarg → now uses `ollama.Client(host=...)`
- Removed 3 dead handler functions from ChatbotBox
- Build tested: ✅ `vite build` passes (Node v22 via VS Code server)
- `/chat/v2` smoke tested: returns valid `{type,content,visualization_spec}` JSON

## Next steps (not yet implemented)
- Wire descriptions artifact into RAG (replace/augment Chroma with DB descriptions)
- Add `/preprocessing/run-all` with `run_table_descriptions=true` end-to-end test
- Render additional PM analytics charts (waiting time, throughput histograms) in `imgs/` slot
- Frontend: add `/chat/v2/context` debug panel to show what DB context LLM receives
