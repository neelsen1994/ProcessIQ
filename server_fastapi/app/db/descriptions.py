"""
LLM-driven table descriptions — ported from scripts/describe_table_detail.py.
Calls Ollama via HTTP to generate structured JSON descriptions for each table.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

OLLAMA_HOST_DEFAULT = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL_DEFAULT = os.getenv("OLLAMA_MODEL", "gpt-oss:20b")

# ─── Prompt construction ──────────────────────────────────────────────────────

_OUTPUT_SCHEMA = {
    "table_purpose": "string (1-2 sentences)",
    "business_entity": "string (e.g., invoice, customer, project, work_record, payment, offer, status_history, junction_table, unknown)",
    "confidence": "number 0..1",
    "key_columns": [
        {"name": "string", "role": "string (pk|fk|timestamp|status|amount|identifier|name|other)", "meaning": "string"}
    ],
    "time_columns": [{"name": "string", "meaning": "string"}],
    "status_columns": [{"name": "string", "meaning": "string"}],
    "suggested_activity_events": [
        {"activity_name": "string", "timestamp_column": "string|null", "trigger": "string (row|timestamp_column|status_change)"}
    ],
    "synonyms": ["list of strings with alternative names/aliases for this table/entity"],
    "notes": ["list of strings"],
}


def _compact_payload(t: Dict[str, Any], max_cols: int = 30) -> Dict[str, Any]:
    cols_meta = t.get("columns_meta", [])[:max_cols]
    cols = [
        {
            "name": c.get("name"),
            "data_type": c.get("data_type"),
            "nullable": c.get("nullable"),
        }
        for c in cols_meta
    ]
    # Omit sample rows for wide tables to keep prompt within context window
    include_sample = len(t.get("columns_meta", [])) <= 40
    return {
        "schema": t.get("schema"),
        "table": t.get("table"),
        "row_count": t.get("row_count"),
        "primary_key": t.get("primary_key", []),
        "foreign_keys": [
            {"column": fk.get("column"), "ref_table": fk.get("ref_table"), "ref_column": fk.get("ref_column")}
            for fk in t.get("foreign_keys", [])
        ],
        "columns": cols,
        "sample": t.get("sample") if include_sample else None,
    }


def _build_prompt(table_payload: Dict[str, Any]) -> str:
    return f"""
You are helping to prepare process mining event logs from an unknown Postgres ERP database.

Task:
Given ONE table's metadata, write a plain-language description and extract process-mining-relevant hints.

Rules:
- Respond with ONLY valid JSON.
- Use the output schema exactly (include all fields).
- If uncertain, set confidence low and explain in notes.
- Use the sample row to infer meaning where possible.
- Do NOT invent columns that aren't present.

Output JSON schema:
{json.dumps(_OUTPUT_SCHEMA, indent=2)}

Table metadata:
{json.dumps(table_payload, indent=2, default=str)}
""".strip()


# ─── Ollama HTTP helpers ───────────────────────────────────────────────────────

def _ollama_generate(
    model: str,
    prompt: str,
    base_url: str,
    temperature: float = 0.2,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    num_predict: Optional[int] = None,
    seed: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
    timeout: int = 300,
) -> str:
    """Non-streaming Ollama generate call."""
    options = {"temperature": temperature}
    if top_p is not None:
        options["top_p"] = top_p
    if top_k is not None:
        options["top_k"] = top_k
    if num_predict is not None:
        options["num_predict"] = num_predict
    if seed is not None:
        options["seed"] = seed
    if repeat_penalty is not None:
        options["repeat_penalty"] = repeat_penalty
    
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "options": options,
    }
    url = base_url.rstrip("/") + "/api/generate"
    r = requests.post(url, json=payload, timeout=timeout)
    r.raise_for_status()
    return r.json()["response"]


def _strip_trailing_commas(s: str) -> str:
    """Remove trailing commas before ] or } — common llama3.1 JSON quirk."""
    return re.sub(r",\s*([}\]])", r"\1", s)


def _parse_json_strict(s: str) -> Dict[str, Any]:
    s = s.strip()
    # Strip markdown code fences
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
        s = re.sub(r"\n?```$", "", s.rstrip())
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in model output")
    candidate = s[start : end + 1]
    # First attempt: strict parse
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    # Second attempt: strip trailing commas
    cleaned = _strip_trailing_commas(candidate)
    return json.loads(cleaned)


# ─── Public API ───────────────────────────────────────────────────────────────

def describe_tables(
    tables: List[Dict[str, Any]],
    model: Optional[str] = None,
    ollama_base_url: Optional[str] = None,
    sleep_between: float = 0.0,
    temperature: float = 0.2,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    num_predict: Optional[int] = None,
    seed: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
    timeout: int = 300,
) -> List[Dict[str, Any]]:
    """
    Generate LLM descriptions for each table in `tables`.

    Args:
        tables:          List of table-info dicts (from schema.introspect_schema).
        model:           Ollama model name (falls back to env OLLAMA_MODEL).
        ollama_base_url: Ollama base URL (falls back to env OLLAMA_HOST).
        sleep_between:   Seconds to sleep between LLM calls (throttle).
        temperature:     LLM temperature.
        timeout:         HTTP timeout for each LLM call.

    Returns:
        List of description dicts; each has '_table' key.
        Failed tables get an 'error' key instead of the structured fields.
    """
    model = model or OLLAMA_MODEL_DEFAULT
    base_url = ollama_base_url or OLLAMA_HOST_DEFAULT
    total = len(tables)
    logger.info("Describing %d tables via model=%s url=%s", total, model, base_url)

    results: List[Dict[str, Any]] = []

    for i, t in enumerate(tables, start=1):
        payload = _compact_payload(t)
        prompt = _build_prompt(payload)
        name = f"{t.get('schema')}.{t.get('table')}"
        logger.info("[%d/%d] Describing %s ...", i, total, name)

        raw = ""
        try:
            raw = _ollama_generate(model, prompt, base_url, temperature=temperature, timeout=timeout)
            obj = _parse_json_strict(raw)
            obj["_table"] = name
            results.append(obj)
        except Exception as exc:
            logger.warning("[%d/%d] Error for %s: %s", i, total, name, exc)
            results.append(
                {
                    "_table": name,
                    "error": str(exc),
                    "raw_output": raw[:2000] if raw else None,
                }
            )

        if sleep_between > 0:
            time.sleep(sleep_between)

    return results
