"""
/chat/v2 — structured chatbot endpoint.

Returns a consistent JSON schema:
  {
    "type": "text" | "table" | "list" | "visualization" | "error",
    "content": "markdown string",
    "data": { ... } | null,
    "visualization_spec": { type, title, x, y, series, data } | null
  }

This preserves backward compatibility — /chat still works as before (SSE streaming).
The new /chat/v2 is for the structured frontend rendering.
"""
from __future__ import annotations

import json
import logging
import os
import re
import traceback
from typing import Any, Dict, List, Optional

import ollama
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.db.artifacts import latest_artifact

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "")  # empty = use default (Docker service)


# ─── Response schema ──────────────────────────────────────────────────────────

class StructuredResponse(BaseModel):
    type: str  # text | table | list | visualization | error | mixed
    content: str  # always a markdown string
    data: Optional[Any] = None
    visualization_spec: Optional[Dict[str, Any]] = None


# ─── Context loading ──────────────────────────────────────────────────────────

def _load_db_context() -> str:
    """Load the latest table descriptions + recipes as LLM context."""
    parts = []

    descriptions = latest_artifact("descriptions.json")
    if descriptions:
        desc_text = "\n".join(
            f"- {d.get('_table', '?')}: {d.get('table_purpose', '')}"
            for d in descriptions[:30]
            if not d.get("error")
        )
        parts.append(f"## Database Tables\n{desc_text}")

    relationships = latest_artifact("relationships.json")
    if relationships:
        edges = relationships.get("edges", [])[:10]
        rel_text = "\n".join(
            f"- {e['from_table']}.{e['from_column']} → {e['to_table']}.{e['to_column']} (conf={e['confidence']:.2f})"
            for e in edges
        )
        parts.append(f"## Key Relationships (top {len(edges)})\n{rel_text}")

    recipes = latest_artifact("recipes.json")
    if recipes:
        rec_text = "\n".join(
            f"- {r['table']}: case_id={r['case_id_column']}, timestamp={r['timestamp_column']}, activity={r.get('activity_column') or 'N/A'}"
            for r in recipes[:10]
        )
        parts.append(f"## Process Mining Recipes\n{rec_text}")

    bi = latest_artifact("bi_metadata.json")
    if bi:
        measures = [m["column"] for m in bi.get("measures", [])[:10]]
        dims = [d["column"] for d in bi.get("dimensions", [])[:10]]
        parts.append(
            f"## BI Metadata\nMeasures: {', '.join(measures)}\nDimensions: {', '.join(dims)}"
        )

    return "\n\n".join(parts) if parts else "No database context available yet. Run preprocessing first."


# ─── Prompt building ──────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """
You are an expert assistant for Process Mining and Business Intelligence (BI).
You have access to a connected PostgreSQL database described in the context below.

When answering:
1. For tabular results — format as a markdown table.
2. For lists of insights — use bullet points (- item).
3. For BI metrics/aggregations — include a JSON visualization spec at the end.
4. For process mining questions — describe dominant transitions, start/end activities, throughput.
5. For SQL queries — wrap them in ```sql blocks.

ALWAYS end your response with a JSON block (```json ... ```) containing:
{
  "response_type": "text" | "table" | "list" | "visualization" | "mixed",
  "visualization_spec": null | {
    "type": "bar" | "line" | "pie" | "table",
    "title": "...",
    "x": "column_name",
    "y": "column_name_or_list",
    "data": []
  }
}

If no visualization applies, set visualization_spec to null.
""".strip()


def _build_prompt(user_query: str, db_context: str) -> str:
    return f"""
{db_context}

---

User question: {user_query}
""".strip()


# ─── Response parsing ─────────────────────────────────────────────────────────

def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    """Extract the last ```json ... ``` block from the LLM output."""
    matches = re.findall(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if not matches:
        return None
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return None


def _strip_json_block(text: str) -> str:
    """Remove trailing ```json ... ``` block from content."""
    return re.sub(r"\s*```json\s*.*?\s*```\s*$", "", text, flags=re.DOTALL).strip()


def _detect_type(text: str, json_meta: Optional[Dict[str, Any]]) -> str:
    if json_meta:
        rt = json_meta.get("response_type", "")
        if rt in {"text", "table", "list", "visualization", "mixed"}:
            return rt
    if "|" in text and "---" in text:
        return "table"
    if re.search(r"^\s*[-*]\s", text, re.MULTILINE):
        return "list"
    return "text"


def _markdown_table_to_data(content: str) -> Optional[List[Dict[str, Any]]]:
    """Parse a markdown table into a list of dicts."""
    lines = [l.strip() for l in content.split("\n") if "|" in l]
    if len(lines) < 2:
        return None
    headers = [h.strip() for h in lines[0].split("|") if h.strip()]
    rows = []
    for line in lines[2:]:
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if len(cells) == len(headers):
            rows.append(dict(zip(headers, cells)))
    return rows if rows else None


# ─── Endpoints ────────────────────────────────────────────────────────────────

class ChatV2Request(BaseModel):
    question: str
    ollama_model: Optional[str] = None


@router.post("/v2", response_model=StructuredResponse)
def chat_v2(req: ChatV2Request):
    """
    Structured chatbot endpoint.
    Returns JSON with {type, content, data, visualization_spec}.
    Does NOT stream — returns a single JSON response.
    """
    db_context = _load_db_context()
    prompt = _build_prompt(req.question, db_context)
    model = req.ollama_model or OLLAMA_MODEL

    try:
        # ollama SDK reads OLLAMA_HOST from env automatically;
        # create a Client explicitly only when OLLAMA_HOST is set to avoid default localhost fallback.
        client = ollama.Client(host=OLLAMA_HOST) if OLLAMA_HOST else ollama
        response = client.chat(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        raw = response["message"]["content"]
    except Exception as exc:
        logger.error("Ollama call failed: %s", exc)
        return StructuredResponse(
            type="error",
            content=f"LLM call failed: {exc}",
        )

    # Parse metadata JSON block
    json_meta = _extract_json_block(raw)
    content_text = _strip_json_block(raw)
    response_type = _detect_type(content_text, json_meta)

    # Extract viz spec
    viz_spec = None
    if json_meta:
        viz_spec = json_meta.get("visualization_spec")

    # Extract structured data from table-type responses
    data = None
    if response_type == "table":
        data = _markdown_table_to_data(content_text)
        if data and viz_spec is None:
            viz_spec = {
                "type": "table",
                "title": req.question[:60],
                "data": data[:100],
            }

    return StructuredResponse(
        type=response_type,
        content=content_text,
        data=data,
        visualization_spec=viz_spec,
    )


@router.get("/v2/context")
def chat_v2_context():
    """Return the DB context that will be injected into chat prompts."""
    return {"context": _load_db_context()}
