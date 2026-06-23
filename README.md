# ProcessIQ — AI-Powered Process Mining & BI Platform for ERP Systems

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docker.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?logo=postgresql&logoColor=white)](https://postgresql.org)
[![Ollama](https://img.shields.io/badge/LLM-Ollama%20%2F%20Local-black?logo=ollama)](https://ollama.com)
[![pm4py](https://img.shields.io/badge/Process%20Mining-pm4py-orange)](https://pm4py.fit.fraunhofer.de/)

---

## Overview

ProcessIQ is a full-stack **process mining and business intelligence platform** that connects to real-world ERP databases, automatically discovers the structure of the data, reconstructs business processes from raw operational tables, and surfaces insights through interactive dashboards and an AI-powered chatbot.

The system was built as applied research for SME craftsmen companies (construction, manufacturing, installation) whose data lives in legacy ERP databases with undocumented schemas and no declared foreign keys. It runs **entirely on-premise** — no cloud required, no data leaves the network.

```
ERP Database  →  Schema Discovery  →  Process Mining  →  BI Dashboards  →  AI Chatbot
(PostgreSQL,      (auto relationship   (pm4py event     (Plotly,          (Ollama LLM +
 MySQL,            inference, ER        logs, DFG,       KPI cards,        LangChain RAG,
 Firebird)         diagram gen)         BPMN, trees)     timelines)        streaming)
```

## Demo

<video src="docs/Medien1.mp4" controls width="100%"></video>

---

## Key Features

### Intelligent Schema Discovery
- Automatically introspects tables, columns, types, indexes and constraints across PostgreSQL, MySQL and Firebird databases
- **Relationship inference engine** with confidence scoring: discovers foreign-key relationships even when none are declared, using column-name heuristics, ID-pattern matching and row-level data sampling
- Generates interactive **ER diagrams** rendered as network graphs in the browser

### Perspective-Based Process Mining
- A "perspective" is a JSON artifact that defines how to assemble an event log from multiple tables (e.g. one case = one construction project)
- The same database can yield multiple perspectives: project lifecycle, customer journey, vendor timeline, employee workload — without code changes
- Supports **Directly-Follows Graphs (DFG), Heuristics Nets, BPMN, and Process Trees** via pm4py
- Includes handcrafted, domain-annotated process models for real client deployments (Reiter & Vogt Bau, Ahrenfeld, Falkner)

### Business Intelligence Dashboards
- Automatic detection of BI-relevant columns: revenue metrics, time dimensions, group-by dimensions
- Interactive Plotly dashboards: trend charts, KPI scorecards, project cost breakdowns, team performance tables
- Date-range and dimension filters with real-time recalculation
- Data quality assessment: completeness, null rates, type consistency

### AI-Powered Chatbot (Local LLM)
- Conversational interface powered by **Ollama** (local inference, 120B parameter model)
- **RAG pipeline**: schema embeddings stored in Chroma vector DB; relevant context injected into every prompt
- Domain knowledge base (61 KB) of business context per client, loaded into the prompt as background
- Real-time streaming responses; supports German and English
- Answers questions about processes, KPIs, anomalies and data quality directly in natural language

### Multi-Tenant Architecture
- Partner-scoped configuration via environment variables (`.env` per deployment)
- Supports four real-world ERP environments tested in production:
  | Partner | Database | Domain |
  |---|---|---|
  | Reiter & Vogt Bau | PostgreSQL | Construction / project management |
  | Ahrenfeld | Firebird (via Docker) | Manufacturing / operations |
  | Falkner | MySQL | Legacy craftsmen ERP |
  | Kotyza | PostgreSQL | Research / demo |

### Production Deployment
- Fully containerised with **Docker Compose** (backend, frontend, Ollama, ChromaDB)
- **Cloudflare Tunnel** + nginx reverse proxy for secure remote access without port forwarding
- GPU-accelerated inference: `nvidia/cuda:12.9.1` base image, LLM runs on local GPU

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        Browser / Client                         │
│  React 19 + Vite   MUI v7   Plotly.js   marked / dompurify     │
└──────────────────────────────┬──────────────────────────────────┘
                               │ HTTP / SSE (streaming)
┌──────────────────────────────▼──────────────────────────────────┐
│                     FastAPI Backend (Python)                     │
│                                                                 │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────────────┐  │
│  │  /preprocess│  │  /pm/*       │  │  /chat  /bi  /er      │  │
│  │  Schema     │  │  Process     │  │  LLM chatbot   BI     │  │
│  │  discovery  │  │  Mining      │  │  dashboards    ER     │  │
│  └──────┬──────┘  └──────┬───────┘  └──────────┬────────────┘  │
│         │                │                      │               │
│  ┌──────▼────────────────▼──────────────────────▼────────────┐  │
│  │              Core Modules                                  │  │
│  │  db/schema.py  db/relationships.py  db/perspectives.py    │  │
│  │  pm/perspective_eventlog.py  analytics/bi_metrics.py      │  │
│  │  rag/  analytics/business_context.py  analytics/prompts   │  │
│  └──────┬──────────────────────────────────────┬─────────────┘  │
└─────────┼────────────────────────────────────  ┼  ───────────────┘
          │                                       │
┌─────────▼──────────┐               ┌───────────▼──────────────┐
│   ERP Databases    │               │    AI / Vector Stack      │
│  PostgreSQL 16     │               │  Ollama (local LLM)       │
│  MySQL (legacy)    │               │  ChromaDB (embeddings)    │
│  Firebird (Docker) │               │  LangChain + sentence-    │
└────────────────────┘               │  transformers             │
                                     └──────────────────────────┘
```

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, Vite 6, Material-UI v7, Plotly.js, axios, dayjs |
| **Backend** | FastAPI, Uvicorn, SQLAlchemy, psycopg2, mysql-connector-python |
| **Process Mining** | pm4py, Graphviz, PyVis, pandas, NumPy, SciPy |
| **AI / LLM** | Ollama, LangChain, ChromaDB, sentence-transformers, Hugging Face transformers, torch |
| **Databases** | PostgreSQL 16, MySQL 8, Firebird (via isql in Docker) |
| **DevOps** | Docker, Docker Compose, nvidia/cuda, Cloudflare Tunnel, nginx |
| **Utilities** | Loguru, Pydantic, Pillow, matplotlib |

---

## Project Structure

```
processiq/
├── server_fastapi/             # FastAPI backend
│   └── app/
│       ├── main.py             # Entry point, routes
│       ├── routers/
│       │   ├── chat_v2.py      # LLM chatbot + RAG (streaming)
│       │   ├── preprocessing.py # Schema onboarding pipeline
│       │   └── er_diagram.py   # ER diagram generation
│       ├── db/                 # Database layer
│       │   ├── schema.py       # Schema introspection
│       │   ├── relationships.py # Relationship inference engine
│       │   ├── perspectives.py # Perspective detection
│       │   ├── recipes.py      # Event log recipe generation
│       │   └── artifacts.py    # Versioned artifact storage
│       ├── pm/                 # Process mining
│       │   ├── perspective_eventlog.py  # Event log builder
│       │   ├── pm_handcrafted.py        # K&S domain model
│       │   ├── pm_handcrafted_Ahrenfeld.py
│       │   └── run_pipeline.py
│       ├── analytics/          # BI & reporting
│       │   ├── bi_metrics.py
│       │   ├── bottlenecks.py
│       │   ├── business_context.py  # 61 KB domain knowledge base
│       │   └── prompt_template.py
│       └── rag/                # Embedding / vector retrieval
├── ki_frontend/                # React + Vite frontend
│   └── src/
│       ├── App.jsx             # Main multi-tab application
│       ├── components/         # 24 reusable UI components
│       │   ├── BIDashboardTab.jsx
│       │   ├── ChatbotBox.jsx
│       │   ├── ProcessGraphSvg.jsx
│       │   ├── ERDiagramTab.jsx
│       │   └── CaseTimeline.jsx
│       └── i18n/               # German / English translations
├── scripts/                    # Standalone exploration scripts
├── sql_scripts/                # Reference SQL queries
├── edge/                       # Cloudflare Tunnel + nginx config
├── server_mcp/                 # FastMCP tool server (emerging)
├── docker-compose.yml
└── .env.example
```

---

## Getting Started

### Prerequisites

- Docker & Docker Compose
- NVIDIA GPU with CUDA drivers (for local LLM inference); CPU-only mode works but is slower
- A PostgreSQL (or MySQL/Firebird) ERP database to connect to

### 1. Clone and configure

```bash
git clone https://github.com/neelsen1994/kinchi_pm_dbexplore.git
cd kinchi_pm_dbexplore
cp .env.example .env
# Edit .env with your database credentials and Ollama model name
```

### 2. Start the stack

```bash
docker compose up --build
```

This starts:
- **Backend** at `http://localhost:8000` (FastAPI + Swagger UI at `/docs`)
- **Frontend** at `http://localhost:5173`
- **Ollama** at `http://localhost:11434`
- **ChromaDB** at `http://localhost:8001`

### 3. Run the onboarding pipeline

Open the frontend, navigate to **Settings → Run Preprocessing**, and let the system:
1. Introspect the schema
2. Infer relationships
3. Detect process perspectives
4. Generate ER diagram data
5. Embed schema into the vector store

Once complete, all tabs (Process Mining, BI Dashboard, ER Diagram, Chatbot) become active.

---

## Design Decisions

**Relationship inference over declared constraints** — Many SME ERP databases have no foreign keys defined. The inference engine uses name normalisation, ID-pattern heuristics and data-level sampling to discover relationships with confidence scores, making the system work on real-world messy data.

**Perspective-based event logs** — Rather than a single hard-coded process view, the system defines "perspectives" (JSON artifacts) that parameterise case IDs, activity tables and timestamp columns. One database yields multiple simultaneous processes without code changes.

**Local LLM only** — All inference runs on Ollama with a locally hosted model. No data is sent to external APIs. This was a hard requirement for the construction and manufacturing clients whose ERP data is confidential.

**Hybrid handcrafted + discovered process models** — Pure algorithm-discovered models are often noisy on sparse ERP data. The system ships domain-annotated handcrafted models per client that serve as high-quality baselines alongside auto-discovered variants.

---

## Data Privacy & GDPR

All sample data, metadata outputs, and artifacts included in this repository are **pseudonymised**. Real company names, customer identifiers, employee names, and any personally identifiable information (PII) have been replaced with synthetic or anonymised equivalents before inclusion. Raw production data from partner companies is never committed to this repository.

The system itself is designed with privacy in mind: all inference runs locally (no data leaves the on-premise network), and the local-only LLM requirement was a deliberate architectural choice driven by client confidentiality requirements.

---

## Context

This project was developed as part of applied research at **Hochschule Offenburg** in collaboration with SME craftsmen companies in the Baden-Württemberg region. The goal was to bring process mining and AI-assisted BI tooling to companies that would otherwise have no access to such technology.

---

## Author

**Debayan Sen** — [debayan.sen1994@gmail.com](mailto:debayan.sen1994@gmail.com)
