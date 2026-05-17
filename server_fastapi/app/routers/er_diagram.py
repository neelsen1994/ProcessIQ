"""
/er-diagram/ — interactive ER diagram HTML + on-demand row sampler.

GET /er-diagram/
    Returns a self-contained HTML page (pyvis + vis.js).  Designed to be
    used either as a downloadable artifact or embedded in an <iframe>.

    Query params:
      filter       — one of FILTER_SPECS keys (default: 'all')
      embed_rows   — '1' to inline top-N rows per table (default: 0, for iframe use)
      rows         — int, rows per table when embed_rows=1 (default: 100)
      partner      — optional partner slug. When 'Ahrenfeld', the diagram is
                     built from cached artifacts (introspect.json /
                     relationships.json) instead of a live Postgres
                     introspection, since Ahrenfeld lives on Firebird.

GET /er-diagram/rows
    Returns JSON {columns, rows} for on-demand row sampling — used by the
    React Dialog when a node is clicked.

    Query params:
      schema       — required (ignored for partner=Ahrenfeld; FB has no schema)
      table        — required
      limit        — int (default: 100, capped at 500)
      partner      — optional. When 'Ahrenfeld', samples via docker exec isql.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from app.db import artifacts as art
from app.db.connection import get_connection
from app.db.er_diagram import (
    FILTER_SPECS,
    build_er_html,
    build_er_html_from_artifacts,
    fetch_table_rows,
)

router = APIRouter(prefix="/er-diagram", tags=["er-diagram"])

_FILTER_PATTERN = "^(" + "|".join(FILTER_SPECS.keys()) + ")$"

# Partners whose source DB is not Postgres — served from cached artifacts.
_ARTIFACT_BACKED_PARTNERS = {"Ahrenfeld"}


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


def _normalize_partner(partner: Optional[str]) -> Optional[str]:
    if not partner:
        return None
    slug = art.partner_slug(partner)
    return slug


@router.get("/", response_class=HTMLResponse)
def get_er_diagram(
    filter: str = Query("all", pattern=_FILTER_PATTERN, alias="filter"),
    embed_rows: int = Query(0, ge=0, le=1),
    rows: int = Query(100, ge=1, le=1000),
    partner: Optional[str] = Query(None),
) -> HTMLResponse:
    slug = _normalize_partner(partner)

    if slug in _ARTIFACT_BACKED_PARTNERS:
        tables = art.latest_artifact("introspect.json", partner=slug)
        relationships = art.latest_artifact("relationships.json", partner=slug)
        if tables is None or relationships is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"No cached introspect/relationships artifacts found for "
                    f"partner {slug!r}. Run the preprocessing pipeline first."
                ),
            )
        try:
            html = build_er_html_from_artifacts(
                tables, relationships, filter_name=filter
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to build ER diagram from artifacts: {exc}",
            )
    else:
        conn = get_connection()
        try:
            html = build_er_html(
                conn,
                filter_name=filter,
                embed_rows=bool(embed_rows),
                rows_per_table=rows,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500, detail=f"Failed to build ER diagram: {exc}"
            )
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
    partner: Optional[str] = Query(None),
) -> JSONResponse:
    slug = _normalize_partner(partner)

    if slug in _ARTIFACT_BACKED_PARTNERS:
        # Force a Firebird connection regardless of the global DB_ENGINE so
        # this works in a mixed-partner deployment (PG primary, FB for
        # Ahrenfeld only).
        conn = get_connection(engine="firebird")
        try:
            from app.db.firebird_schema import fetch_table_rows_firebird
            data = fetch_table_rows_firebird(conn, table, limit=limit)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            conn.close()
    else:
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
