#!/usr/bin/env python3
"""
hybrid_relationship_graph.py (with progress logs)

Build a HYBRID relationship graph for Postgres schemas that often lack FK constraints.

It combines:
1) Declared FKs (from your inspect JSON)
2) Inferred name-based matching (child column name == parent PK name, same type)
3) Inferred ID-pattern / fuzzy matching (similar names after normalization, token match, etc.)
4) Data-level validation: checks value overlap child_col -> parent_pk

Inputs:
- A JSON produced by your inspect script (list of table objects)
Outputs:
- relationships_all.json (edges with confidence + evidence)

Usage:
  python hybrid_relationship_graph.py \
    --inspect inspect_tables_output.json \
    --out relationships_all.json \
    --validate-data \
    --max-distinct 20000 \
    --sample-rows 200000

DB connection for data-level validation uses env vars:
  PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD
"""

import argparse
import json
import os
import re
import sys
import time
from difflib import SequenceMatcher
from typing import Any, Dict, List, Tuple

import pg8000


# ---------------------------
# Logging helpers
# ---------------------------

def log(msg: str):
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)

def every(n: int, i: int) -> bool:
    return n > 0 and (i % n == 0)


# ---------------------------
# Helpers: name normalization
# ---------------------------

ID_SUFFIXES = ("_id", "id", "_nr", "nr", "_no", "no", "_num", "num", "_number", "number", "_code", "code")
STOP_TOKENS = {"tbl", "table", "t", "x", "data", "ref", "fk", "pk"}

def normalize_name(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r'["`\']', "", s)
    s = s.replace("-", "_")
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"__+", "_", s)
    s = re.sub(r"^(tbl_|t_)+", "", s)  # remove common prefixes

    for suf in ID_SUFFIXES:
        if s.endswith(suf):
            s = s[: -len(suf)]
            break

    return s.strip("_")

def tokenize(s: str) -> List[str]:
    s = s.lower()
    s = re.sub(r"[^a-z0-9_]+", "_", s)
    return [t for t in s.split("_") if t and t not in STOP_TOKENS]

def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()

def sql_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# ---------------------------
# Schema structures
# ---------------------------

def col_type_key(cm: Dict[str, Any]) -> str:
    udt = (cm.get("udt_name") or "").lower()
    dt = (cm.get("data_type") or "").lower()

    if udt in {"int2", "int4", "int8", "serial", "bigserial"} or "int" in dt:
        return "int"
    if udt == "uuid":
        return "uuid"
    if "timestamp" in dt or udt in {"timestamptz", "timestamp"}:
        return "timestamp"
    if dt == "date":
        return "date"
    if "numeric" in dt or "decimal" in dt or udt == "numeric":
        return "numeric"
    if "char" in dt or "text" in dt or udt in {"varchar", "bpchar", "text"}:
        return "text"
    if "bool" in dt or udt == "bool":
        return "bool"
    return udt or dt or "unknown"

def load_inspect(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def table_key(schema: str, table: str) -> str:
    return f"{schema}.{table}"

def build_table_index(inspect: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    idx = {}
    for t in inspect:
        schema = t.get("schema")
        table = t.get("table")
        if not schema or not table:
            continue
        idx[table_key(schema, table)] = t
    return idx

def build_column_index(table_obj: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    cols_meta = table_obj.get("columns_meta") or []
    return {c.get("name"): c for c in cols_meta if c.get("name")}


# ---------------------------
# Edge representation
# ---------------------------

def edge_id(from_table: str, from_col: str, to_table: str, to_col: str) -> str:
    return f"{from_table}.{from_col} -> {to_table}.{to_col}"

def add_edge(
    edges: Dict[str, Dict[str, Any]],
    from_table: str,
    from_col: str,
    to_table: str,
    to_col: str,
    edge_type: str,
    confidence: float,
    evidence: Dict[str, Any],
):
    eid = edge_id(from_table, from_col, to_table, to_col)
    existing = edges.get(eid)
    if existing is None or confidence > existing["confidence"]:
        edges[eid] = {
            "from_table": from_table,
            "from_column": from_col,
            "to_table": to_table,
            "to_column": to_col,
            "type": edge_type,
            "confidence": round(float(confidence), 4),
            "evidence": evidence,
        }


# ---------------------------
# Technique 1: Declared FK
# ---------------------------

def add_declared_fk_edges(edges: Dict[str, Dict[str, Any]], tables_idx: Dict[str, Dict[str, Any]]):
    count = 0
    for tk, t in tables_idx.items():
        for fk in (t.get("foreign_keys") or []):
            col = fk.get("column")
            ref_schema = fk.get("ref_schema")
            ref_table = fk.get("ref_table")
            ref_col = fk.get("ref_column")
            if not (col and ref_schema and ref_table and ref_col):
                continue
            add_edge(
                edges,
                from_table=tk,
                from_col=col,
                to_table=table_key(ref_schema, ref_table),
                to_col=ref_col,
                edge_type="declared_fk",
                confidence=1.0,
                evidence={"constraint": fk.get("constraint")},
            )
            count += 1
    log(f"Declared FK edges added: {count}")


# ---------------------------
# Technique 2: Name-based matching
# ---------------------------

def infer_name_based_edges(edges: Dict[str, Dict[str, Any]], tables_idx: Dict[str, Dict[str, Any]]):
    pk_map: Dict[str, List[Tuple[str, str]]] = {}
    for tk, t in tables_idx.items():
        pk_cols = t.get("primary_key") or []
        if not pk_cols:
            continue
        col_idx = build_column_index(t)
        pks = []
        for pk in pk_cols:
            cm = col_idx.get(pk)
            if cm:
                pks.append((pk, col_type_key(cm)))
        if pks:
            pk_map[tk] = pks

    start_edges = len(edges)
    for child_tk, child in tables_idx.items():
        child_cols = build_column_index(child)
        for child_col, child_cm in child_cols.items():
            ctype = col_type_key(child_cm)
            if ctype in {"timestamp", "date", "text", "bool"}:
                continue
            for parent_tk, parent_pks in pk_map.items():
                if parent_tk == child_tk:
                    continue
                for pk_col, pk_type in parent_pks:
                    if child_col == pk_col and ctype == pk_type:
                        add_edge(
                            edges,
                            from_table=child_tk,
                            from_col=child_col,
                            to_table=parent_tk,
                            to_col=pk_col,
                            edge_type="inferred_name_match",
                            confidence=0.90,
                            evidence={
                                "reason": "child_col == parent_pk_col and types match",
                                "child_type": ctype,
                                "parent_type": pk_type,
                            },
                        )

    log(f"Name-based inferred edges added: {len(edges) - start_edges}")


# ---------------------------
# Technique 3: ID-pattern / fuzzy matching
# ---------------------------

def infer_pattern_edges(
    edges: Dict[str, Dict[str, Any]],
    tables_idx: Dict[str, Dict[str, Any]],
    min_similarity: float = 0.84,
):
    pk_catalog: List[Dict[str, Any]] = []
    for parent_tk, parent in tables_idx.items():
        pk_cols = parent.get("primary_key") or []
        if not pk_cols:
            continue
        parent_col_idx = build_column_index(parent)
        parent_table_token = normalize_name(parent_tk.split(".", 1)[1])
        for pk in pk_cols:
            cm = parent_col_idx.get(pk)
            if not cm:
                continue
            pk_catalog.append({
                "parent_table": parent_tk,
                "parent_table_token": parent_table_token,
                "pk_col": pk,
                "pk_norm": normalize_name(pk),
                "pk_tokens": set(tokenize(pk)),
                "pk_type": col_type_key(cm),
            })

    start_edges = len(edges)
    checked = 0
    added = 0

    for child_tk, child in tables_idx.items():
        child_cols = build_column_index(child)
        child_table_name = child_tk.split(".", 1)[1]
        child_table_tokens = set(tokenize(child_table_name))

        for child_col, child_cm in child_cols.items():
            ctype = col_type_key(child_cm)
            if ctype in {"timestamp", "date", "bool"}:
                continue

            child_norm = normalize_name(child_col)
            child_tokens = set(tokenize(child_col))

            for pkinfo in pk_catalog:
                checked += 1
                parent_tk = pkinfo["parent_table"]
                if parent_tk == child_tk:
                    continue
                if ctype != pkinfo["pk_type"]:
                    continue

                sim = similarity(child_norm, pkinfo["pk_norm"])
                token_bonus = 0.0

                if pkinfo["parent_table_token"] and pkinfo["parent_table_token"] in child_norm:
                    token_bonus += 0.06

                shared = len(child_tokens.intersection(pkinfo["pk_tokens"]))
                if shared > 0:
                    token_bonus += min(0.06, 0.02 * shared)

                if pkinfo["parent_table_token"] in child_tokens and len(child_tokens.intersection(child_table_tokens)) > 0:
                    token_bonus += 0.04

                score = sim + token_bonus
                if score >= min_similarity:
                    conf = min(0.88, max(0.72, score))
                    before = len(edges)
                    add_edge(
                        edges,
                        from_table=child_tk,
                        from_col=child_col,
                        to_table=parent_tk,
                        to_col=pkinfo["pk_col"],
                        edge_type="inferred_pattern_match",
                        confidence=conf,
                        evidence={
                            "child_norm": child_norm,
                            "parent_pk_norm": pkinfo["pk_norm"],
                            "similarity": round(sim, 4),
                            "token_bonus": round(token_bonus, 4),
                            "score": round(score, 4),
                            "type": ctype,
                        },
                    )
                    if len(edges) > before:
                        added += 1

    log(f"Pattern/fuzzy matching checked ~{checked:,} pairs; edges added: {len(edges) - start_edges} (new best edges: {added})")


# ---------------------------
# Technique 4: Data-level validation (strongest)
# ---------------------------

def connect_db_from_env():

    host = '141.79.71.206'
    port = 5433
    db = 'kotyza'
    user = 'dsen1'
    pwd = 'DsEn1_dev_KINCHI'

    #host = os.getenv("PGHOST")
    #port = int(os.getenv("PGPORT", "5432"))
    #db = os.getenv("PGDATABASE")
    #user = os.getenv("PGUSER")
    #pwd = os.getenv("PGPASSWORD")

    missing = [k for k, v in [("PGHOST", host), ("PGDATABASE", db), ("PGUSER", user), ("PGPASSWORD", pwd)] if not v]
    if missing:
        raise RuntimeError(
            "Missing DB env vars for validation: " + ", ".join(missing) +
            ". Set PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD."
        )

    log(f"Connecting to Postgres for validation: host={host} port={port} db={db} user={user}")
    return pg8000.connect(host=host, port=port, database=db, user=user, password=pwd)

def validate_edge_overlap(
    cur,
    child_schema: str,
    child_table: str,
    child_col: str,
    parent_schema: str,
    parent_table: str,
    parent_pk: str,
    max_distinct: int,
    sample_rows: int,
) -> Dict[str, Any]:
    cs, ct = sql_ident(child_schema), sql_ident(child_table)
    ps, pt = sql_ident(parent_schema), sql_ident(parent_table)
    cc, pk = sql_ident(child_col), sql_ident(parent_pk)

    sql = f"""
      WITH child_vals AS (
        SELECT {cc} AS v
        FROM {cs}.{ct}
        WHERE {cc} IS NOT NULL
        LIMIT {int(sample_rows)}
      ),
      distinct_vals AS (
        SELECT DISTINCT v
        FROM child_vals
        LIMIT {int(max_distinct)}
      )
      SELECT
        (SELECT COUNT(*) FROM distinct_vals) AS distinct_child,
        (SELECT COUNT(*) FROM distinct_vals dv
          WHERE EXISTS (
            SELECT 1 FROM {ps}.{pt} p WHERE p.{pk} = dv.v
          )
        ) AS matched_in_parent
    """
    cur.execute(sql)
    distinct_child, matched = cur.fetchone()
    distinct_child = int(distinct_child or 0)
    matched = int(matched or 0)
    ratio = (matched / distinct_child) if distinct_child > 0 else 0.0

    return {
        "distinct_child_sample": distinct_child,
        "matched_in_parent": matched,
        "overlap_ratio": round(ratio, 4),
    }

def apply_data_validation(
    edges: Dict[str, Dict[str, Any]],
    tables_idx: Dict[str, Dict[str, Any]],
    max_distinct: int,
    sample_rows: int,
    min_ratio_accept: float = 0.90,
    min_ratio_upgrade: float = 0.97,
    log_every_n: int = 10,
):
    """
    Validate inferred edges with DB queries and:
      - upgrade to inferred_data_match if overlap is very high
      - bump confidence for good overlaps
      - downgrade for poor overlaps
    """
    # Filter edges that are worth validating
    candidates = []
    for eid, e in edges.items():
        if e["type"] == "declared_fk":
            continue
        # Only validate if parent side looks like an actual PK per metadata
        parent_obj = tables_idx.get(e["to_table"], {})
        if e["to_column"] in (parent_obj.get("primary_key") or []):
            candidates.append(eid)

    log(f"Data validation enabled. Candidate inferred edges to validate: {len(candidates)}")
    if not candidates:
        log("No candidate edges found for data validation (maybe no PKs?). Skipping.")
        return

    conn = connect_db_from_env()
    cur = conn.cursor()

    upgraded = 0
    bumped = 0
    downgraded = 0
    errors = 0

    try:
        for i, eid in enumerate(candidates, start=1):
            e = edges[eid]
            child_tk = e["from_table"]
            parent_tk = e["to_table"]
            child_col = e["from_column"]
            parent_pk = e["to_column"]

            child_schema, child_table = child_tk.split(".", 1)
            parent_schema, parent_table = parent_tk.split(".", 1)

            if every(log_every_n, i) or i == 1:
                log(f"[VALIDATE {i}/{len(candidates)}] {child_tk}.{child_col} -> {parent_tk}.{parent_pk} (type={e['type']}, conf={e['confidence']})")

            try:
                stats = validate_edge_overlap(
                    cur,
                    child_schema, child_table, child_col,
                    parent_schema, parent_table, parent_pk,
                    max_distinct=max_distinct,
                    sample_rows=sample_rows,
                )
            except Exception as ex:
                errors += 1
                e["evidence"]["data_validation_error"] = str(ex)
                if every(log_every_n, i) or i == 1:
                    log(f"  !! validation error: {ex}")
                continue

            ratio = float(stats["overlap_ratio"])
            e["evidence"]["data_validation"] = stats

            # Apply upgrades/downgrades
            if ratio >= min_ratio_upgrade:
                e["type"] = "inferred_data_match"
                e["confidence"] = 0.95
                e["evidence"]["reason_upgrade"] = f"overlap_ratio >= {min_ratio_upgrade}"
                upgraded += 1
                if every(log_every_n, i) or i == 1:
                    log(f"  ✅ overlap={ratio:.4f} -> UPGRADE to inferred_data_match (conf=0.95)")
            elif ratio >= min_ratio_accept:
                e["confidence"] = round(min(0.93, float(e["confidence"]) + 0.04), 4)
                e["evidence"]["reason_upgrade"] = f"overlap_ratio >= {min_ratio_accept}"
                bumped += 1
                if every(log_every_n, i) or i == 1:
                    log(f"  👍 overlap={ratio:.4f} -> keep, bump conf to {e['confidence']}")
            else:
                e["confidence"] = round(min(float(e["confidence"]), 0.60 + 0.30 * ratio), 4)
                e["evidence"]["reason_downgrade"] = f"overlap_ratio < {min_ratio_accept}"
                downgraded += 1
                if every(log_every_n, i) or i == 1:
                    log(f"  ⚠️ overlap={ratio:.4f} -> downgrade conf to {e['confidence']}")

        log("Data validation summary:")
        log(f"  upgraded:   {upgraded}")
        log(f"  bumped:     {bumped}")
        log(f"  downgraded: {downgraded}")
        log(f"  errors:     {errors}")

    finally:
        cur.close()
        conn.close()
        log("Closed DB connection for validation.")


# ---------------------------
# Build graph + export
# ---------------------------

def build_graph_payload(edges: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    nodes = set()
    for e in edges.values():
        nodes.add(e["from_table"])
        nodes.add(e["to_table"])

    out_adj: Dict[str, List[str]] = {n: [] for n in nodes}
    in_adj: Dict[str, List[str]] = {n: [] for n in nodes}

    for e in edges.values():
        eid = edge_id(e["from_table"], e["from_column"], e["to_table"], e["to_column"])
        out_adj[e["from_table"]].append(eid)
        in_adj[e["to_table"]].append(eid)

    return {
        "nodes": sorted(nodes),
        "edges": list(edges.values()),
        "adjacency": {"out": out_adj, "in": in_adj},
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect", required=True, help="Path to inspect JSON (output of your inspect script)")
    ap.add_argument("--out", default="relationships_all.json", help="Output file path")
    ap.add_argument("--min-similarity", type=float, default=0.84, help="Min score for pattern/fuzzy matching")
    ap.add_argument("--validate-data", action="store_true", help="Run data-level validation (needs PG* env vars)")
    ap.add_argument("--max-distinct", type=int, default=20000, help="Max distinct child values for overlap validation")
    ap.add_argument("--sample-rows", type=int, default=200000, help="Max rows sampled from child table for overlap validation")
    ap.add_argument("--log-every", type=int, default=10, help="During validation, log every N edges (default 10)")
    args = ap.parse_args()

    t0 = time.time()
    log(f"Loading inspect JSON: {args.inspect}")
    inspect = load_inspect(args.inspect)
    log(f"Loaded {len(inspect)} table entries")

    tables_idx = build_table_index(inspect)
    log(f"Indexed {len(tables_idx)} tables with (schema.table) keys")

    edges: Dict[str, Dict[str, Any]] = {}

    log("Step 1/4: Adding declared FK edges...")
    add_declared_fk_edges(edges, tables_idx)
    log(f"Total edges so far: {len(edges)}")

    log("Step 2/4: Inferring name-based edges (exact PK name match + type match)...")
    infer_name_based_edges(edges, tables_idx)
    log(f"Total edges so far: {len(edges)}")

    log("Step 3/4: Inferring pattern/fuzzy edges (ID-pattern matching)...")
    infer_pattern_edges(edges, tables_idx, min_similarity=args.min_similarity)
    log(f"Total edges so far: {len(edges)}")

    log("Step 4/4: Data-level validation (optional)...")
    if args.validate_data:
        apply_data_validation(
            edges,
            tables_idx,
            max_distinct=args.max_distinct,
            sample_rows=args.sample_rows,
            log_every_n=max(1, args.log_every),
        )
    else:
        log("Data validation disabled (run with --validate-data to enable)")

    payload = build_graph_payload(edges)

    log(f"Writing output: {args.out}")
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    dt = time.time() - t0
    log(f"Done. Nodes={len(payload['nodes'])}, Edges={len(payload['edges'])}, Time={dt:.1f}s")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Interrupted by user (Ctrl+C). Exiting.")
        sys.exit(130)
