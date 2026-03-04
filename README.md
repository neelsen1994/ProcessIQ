# KINCHI_PM_DBExplore

A lightweight Python project for inspecting and summarizing PostgreSQL database schemas.

This repository provides a set of scripts and metadata files that help you explore table structures, relationships, and other useful information in a PostgreSQL database. The tools were originally built to support the Kinchi PM data model but are generic enough to apply to other databases.

---

## 🧭 Repository Structure

```
README.md
requirements.txt

├─ db_meta/                   # Generated metadata and inspection outputs
│   ├─ inspect_schema_table_all.json
│   ├─ inspect_tables_output.json
│   ├─ PM_Recipes.txt
│   ├─ relationships_all_validated.json
│   ├─ relationships_all.json
│   ├─ table_descriptions_30.json
│   ├─ table_descriptions.json
│   └─ table_summaries.txt

├─ output/                    # Example CSV outputs from scripts
│   └─ project_cycle_event_log.csv

├─ scripts/                   # Analysis and helper Python scripts
│   ├─ describe_table.py
│   ├─ hybrid_relationship_graph.py
│   ├─ inspect_tables_extra.py
│   ├─ inspect_tables.py
│   ├─ library_test.py
│   ├─ llm_query.py
│   ├─ pm_graph.py
│   └─ summarize_tables.py

└─ sql_scripts/               # Sample SQL queries used during exploration
    ├─ All_Query_List.sql
    ├─ PK_FK_query.sql
    ├─ show_nonempty_tables.sql
    └─ simple_query.sql
```

---

## 🚀 Getting Started

### Requirements

- Python 3.8+ (virtual environment recommended)
- Dependencies listed in `requirements.txt`

Install the requirements:

```bash
python -m pip install -r requirements.txt
```

### Usage

First, configure your database connection details. Most scripts assume a `psycopg2` or similar connection to a PostgreSQL database. You can modify the connection parameters directly inside the scripts or use environment variables as needed.

Run inspections or summarizations with commands like:

```bash
python scripts/inspect_tables.py
python scripts/summarize_tables.py
```

Each script contains a `main` function and can be executed directly. Review the docstrings at the top of the file for more details.

### Example Output

- Metadata files generated in `db_meta/` contain JSON descriptions of tables and relationships.
- CSV exports (e.g., `output/project_cycle_event_log.csv`) demonstrate how results can be saved.

---

## 🛠️ Scripts Overview

* `inspect_tables.py` - Retrieve schema information and primary/foreign key relationships.
* `inspect_tables_extra.py` - Additional inspection logic including indexes and constraints.
* `describe_table.py` - Print a human-readable description of a specified table.
* `summarize_tables.py` - Produce summaries (column counts, types, nullability, etc.) for all tables.
* `hybrid_relationship_graph.py` & `pm_graph.py` - Generate visual graph representations of relationships.
* `llm_query.py` - Interface with an LLM to answer questions about the schema (requires API keys).
* `library_test.py` - Basic tests to verify script functionality.

Refer to the top of each script for usage examples and options.

---

## 📁 Metadata and Output Files

All generated JSON, CSV, and text outputs are stored in `db_meta/` and `output/`. These files help persist inspection results and can be consumed by other tools or documentation.

---


