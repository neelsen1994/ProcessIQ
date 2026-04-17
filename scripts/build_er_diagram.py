#!/usr/bin/env python3
"""
build_er_diagram.py

Generate a downloadable, interactive ER diagram HTML for the connected
PostgreSQL database.  Uses the existing introspection + relationship
inference from server_fastapi.app.db.

Usage (run from repo root so `server_fastapi` is importable):

    python scripts/build_er_diagram.py \
        --out er_diagram.html \
        --filter all \
        --rows 100 \
        --embed-rows

DB connection is read from .env via server_fastapi.app.db.connection.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _add_server_to_path() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    server_root = repo_root / "server_fastapi"
    for p in (str(server_root), str(repo_root)):
        if p not in sys.path:
            sys.path.insert(0, p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="er_diagram.html", help="Output HTML path")
    ap.add_argument(
        "--filter",
        choices=("all", "declared_fk", "data_validated", "name_match", "fuzzy_pattern"),
        default="all",
        help="Which relationship types to include in the diagram",
    )
    ap.add_argument(
        "--rows",
        type=int,
        default=100,
        help="Rows to embed per table (only used with --embed-rows)",
    )
    ap.add_argument(
        "--embed-rows",
        action="store_true",
        help="Embed top-N rows per table into the HTML so the file is fully offline",
    )
    ap.add_argument(
        "--include-empty-tables",
        action="store_true",
        help="Include tables with zero rows (default: skip them)",
    )
    args = ap.parse_args()

    _add_server_to_path()

    from app.db.connection import get_connection
    from app.db.er_diagram import build_er_html

    print(f"Connecting to DB …", flush=True)
    conn = get_connection()
    try:
        print(f"Building ER diagram (filter={args.filter}, embed_rows={args.embed_rows}) …", flush=True)
        html = build_er_html(
            conn,
            filter_name=args.filter,
            embed_rows=args.embed_rows,
            rows_per_table=args.rows,
            skip_empty_tables=not args.include_empty_tables,
        )
    finally:
        conn.close()

    out_path = Path(args.out).resolve()
    out_path.write_text(html, encoding="utf-8")
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Wrote {out_path} ({size_mb:.2f} MB)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        sys.exit(130)
