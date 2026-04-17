"""
/er-diagram/ — interactive ER diagram HTML + on-demand row sampler.

GET /er-diagram/
    Returns a self-contained HTML page (pyvis + vis.js).  Designed to be
    used either as a downloadable artifact or embedded in an <iframe>.

    Query params:
      mode         — 'declared_only' | 'inferred' | 'validated' (default: inferred)
      embed_rows   — '1' to inline top-N rows per table (default: 0, for iframe use)
      rows         — int, rows per table when embed_rows=1 (default: 100)

GET /er-diagram/rows
    Returns JSON {columns, rows} for on-demand row sampling — used by the
    React Dialog when a node is clicked.

    Query params:
      schema       — required
      table        — required
      limit        — int (default: 100, capped at 500)
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from app.db.connection import get_connection
from app.db.er_diagram import FILTER_SPECS, build_er_html, fetch_table_rows

router = APIRouter(prefix="/er-diagram", tags=["er-diagram"])

_FILTER_PATTERN = "^(" + "|".join(FILTER_SPECS.keys()) + ")$"


def _json_safe(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        try:
            return bytes(v).decode("utf-8", errors="replace")
        except Exception:
            return repr(v)
    if isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


@router.get("/", response_class=HTMLResponse)
def get_er_diagram(
    filter: str = Query("all", pattern=_FILTER_PATTERN, alias="filter"),
    embed_rows: int = Query(0, ge=0, le=1),
    rows: int = Query(100, ge=1, le=1000),
) -> HTMLResponse:
    conn = get_connection()
    try:
        html = build_er_html(
            conn,
            filter_name=filter,
            embed_rows=bool(embed_rows),
            rows_per_table=rows,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to build ER diagram: {exc}")
    finally:
        conn.close()

    headers = {}
    if embed_rows:
        headers["Content-Disposition"] = 'attachment; filename="er_diagram.html"'
    return HTMLResponse(content=html, headers=headers)


@router.get("/rows")
def get_table_rows(
    schema: str = Query(..., min_length=1),
    table: str = Query(..., min_length=1),
    limit: int = Query(100, ge=1, le=500),
) -> JSONResponse:
    conn = get_connection()
    try:
        data = fetch_table_rows(conn, schema, table, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()

    rows_safe = [
        {c: _json_safe(v) for c, v in row.items()}
        for row in data["rows"]
    ]
    return JSONResponse(
        content={
            "schema": schema,
            "table": table,
            "columns": data["columns"],
            "rows": rows_safe,
            "row_count": len(rows_safe),
        }
    )
