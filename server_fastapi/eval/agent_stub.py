"""Minimal text-to-SQL agent used for Level 2 ("agent mode") eval.

This is a deliberately small, decoupled reproduction of the core capability
tested — NL question -> SQL -> execution — using the same `ollama.chat`
call pattern as `app/main.py` / `app/routers/chat_v2.py`. It talks to the
`rechnung` fixture table (see db.py), not the real chat_v2 tool-calling
pipeline, so this file has no dependency on FastAPI/langchain/pm4py and can
be run standalone with just `ollama` installed.

Extension point: to eval the *real* production agent end-to-end instead of
this stub, replace `generate_sql()` with an HTTP call to the running
`/chat/v2` endpoint (SSE) and pull the SQL out of its tool-call trace — see
eval/README.md "Extending to the real agent".
"""
from __future__ import annotations

import os
import re
from typing import Optional

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")

_SCHEMA_DESCRIPTION = """
Table `rechnung` (invoice data), columns:
  RNUMMER TEXT                       -- invoice number
  KUNDENNR TEXT                      -- customer number
  BETRAG REAL                        -- gross invoice amount
  netto REAL                         -- net invoice amount
  paid_amount REAL                   -- amount actually paid so far
  invoice_date TEXT                  -- ISO date the invoice was issued
  BUCHUNGSDA TEXT                    -- ISO date the invoice was booked
  difference_FAELLIG_LASTPAYDATE REAL -- days between due date and last payment
                                         (negative = paid late / still overdue)
"""

_SYSTEM_PROMPT = f"""You are a text-to-SQL assistant for a SQLite database.
{_SCHEMA_DESCRIPTION}
Given a question, respond with ONLY a single SQL query in a ```sql code block.
Do not explain. Use SQLite syntax (e.g. `substr()` for date parts)."""


def is_llm_available() -> bool:
    try:
        import httpx

        httpx.get(f"{OLLAMA_HOST.rstrip('/')}/api/tags", timeout=2.0)
        return True
    except Exception:
        return False


def extract_sql(text: str) -> Optional[str]:
    match = re.search(r"```sql\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # fall back: model answered without fencing — take the whole reply if it looks like SQL
    stripped = text.strip()
    if re.match(r"(?i)^\s*(select|with)\b", stripped):
        return stripped
    return None


def generate_sql(question: str, model: str = OLLAMA_MODEL) -> Optional[str]:
    import ollama

    client = ollama.Client(host=OLLAMA_HOST)
    response = client.chat(
        model=model,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        options={"temperature": 0},
    )
    content = response["message"]["content"]
    return extract_sql(content)
