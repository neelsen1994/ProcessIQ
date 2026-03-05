#############################################################################################################
# This script reads the output from inspect_tables_output_detail.json, which contains detailed metadata about 
# the tables in the database, and generates a structured JSON description of each table's likely purpose, key 
# columns, and relevance for process mining. The descriptions are generated using an LLM (e.g., Ollama) by 
# sending the table metadata as a prompt and asking for a structured JSON response. The output is saved to 
# table_descriptions.json. This is a more advanced version of summarize_tables.py, which only generated 
# plain-text summaries.    
#############################################################################################################

#!/usr/bin/env python3
import argparse
import json
import os
import time
import requests

def compact_table_payload(t: dict, max_cols=60):
    cols_meta = t.get("columns_meta", [])[:max_cols]
    cols = []
    for c in cols_meta:
        cols.append({
            "name": c.get("name"),
            "data_type": c.get("data_type"),
            "udt_name": c.get("udt_name"),
            "nullable": c.get("nullable"),
            "default": c.get("default"),
        })
    return {
        "schema": t.get("schema"),
        "table": t.get("table"),
        "row_count": t.get("row_count"),
        "primary_key": t.get("primary_key", []),
        "foreign_keys": t.get("foreign_keys", []),
        "unique_constraints": t.get("unique_constraints", []),
        "columns": cols,
        "sample": t.get("sample"),
    }

def ollama_generate(model: str, prompt: str, base_url: str, temperature: float = 0.2) -> str:
    url = base_url.rstrip("/") + "/api/generate"
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": temperature,
        },
    }
    r = requests.post(url, json=payload, timeout=300)
    r.raise_for_status()
    return r.json()["response"]

def ollama_generate_stream(model: str, prompt: str, base_url: str, temperature: float = 0.2):
    url = base_url.rstrip("/") + "/api/generate"

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "keep_alive": "10m",        # <-- stays outside "options"
        "options": {
            "temperature": temperature,
        #    "top_p": 0.9,
        #    "num_predict": 1000,
        #    "repeat_penalty": 1.1
        }
    }

    with requests.post(url, json=payload, stream=True, timeout=600) as r:
        r.raise_for_status()

        full_response = ""

        for line in r.iter_lines():
            if not line:
                continue

            data = json.loads(line.decode("utf-8"))
            chunk = data.get("response", "")
            done = data.get("done", False)

            if chunk:
                print(chunk, end="", flush=True)   # 👈 stream to stdout
                full_response += chunk

            if done:
                break

        print("\n")  # newline after complete response

    return full_response

def build_prompt(table_payload: dict) -> str:
    schema = {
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
        "notes": ["list of strings"]
    }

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
{json.dumps(schema, indent=2)}

Table metadata:
{json.dumps(table_payload, indent=2, default=str)}
""".strip()

def parse_json_strict(s: str):
    # Some models might wrap JSON in text; try to extract first JSON object
    s = s.strip()
    if s.startswith("```"):
        s = s.strip("`")
    # find first '{' and last '}'
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in model output")
    return json.loads(s[start:end+1])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect", required=True, help="inspect JSON from your inspect script")
    ap.add_argument("--out", default="table_descriptions.json")
    ap.add_argument("--model", default=os.getenv("OLLAMA_MODEL", "llama3"))
    ap.add_argument("--base-url", default=os.getenv("OLLAMA_URL", "http://localhost:11434"))
    ap.add_argument("--limit", type=int, default=0, help="limit number of tables (0 = all)")
    ap.add_argument("--sleep", type=float, default=0.0, help="sleep seconds between calls")
    args = ap.parse_args()

    with open(args.inspect, "r", encoding="utf-8") as f:
        tables = json.load(f)

    if args.limit and args.limit > 0:
        tables = tables[:args.limit]

    results = []
    total = len(tables)
    print(f"Generating descriptions for {total} tables using model={args.model} url={args.base_url}", flush=True)

    for i, t in enumerate(tables, start=1):
        table_payload = compact_table_payload(t)
        prompt = build_prompt(table_payload)

        name = f"{t.get('schema')}.{t.get('table')}"
        print(f"[{i}/{total}] describing {name} ...", flush=True)

        try:
            raw = ollama_generate_stream(args.model, prompt, args.base_url)
            obj = parse_json_strict(raw)
            obj["_table"] = name
            results.append(obj)
        except Exception as e:
            results.append({
                "_table": name,
                "error": str(e),
                "raw_output": raw[:2000] if "raw" in locals() else None,
            })
            print(f"  !! error: {e}", flush=True)

        if args.sleep > 0:
            time.sleep(args.sleep)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print(f"Saved: {args.out}", flush=True)

if __name__ == "__main__":
    main()
