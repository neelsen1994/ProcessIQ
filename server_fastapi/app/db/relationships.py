"""
Relationship inference — ported from scripts/hybrid_relationship_graph.py.
Works on the list-of-table-dicts produced by schema.introspect_schema().
"""
from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ─── Name helpers ─────────────────────────────────────────────────────────────

ID_SUFFIXES = ("_id", "id", "_nr", "nr", "_no", "no", "_num", "num", "_number", "number", "_code", "code")
STOP_TOKENS = {"tbl", "table", "t", "x", "data", "ref", "fk", "pk"}


def normalize_name(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r'["`\']', "", s)
    s = s.replace("-", "_")
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"__+", "_", s)
    s = re.sub(r"^(tbl_|t_)+", "", s)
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


# ─── Column type normalization ────────────────────────────────────────────────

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


# ─── Edge helpers ─────────────────────────────────────────────────────────────

def _edge_id(from_table: str, from_col: str, to_table: str, to_col: str) -> str:
    return f"{from_table}.{from_col} -> {to_table}.{to_col}"


def _add_edge(
    edges: Dict[str, Dict[str, Any]],
    from_table: str,
    from_col: str,
    to_table: str,
    to_col: str,
    edge_type: str,
    confidence: float,
    evidence: Dict[str, Any],
) -> None:
    eid = _edge_id(from_table, from_col, to_table, to_col)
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


def _build_table_index(tables: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    idx = {}
    for t in tables:
        schema = t.get("schema")
        table = t.get("table")
        if schema and table:
            idx[f"{schema}.{table}"] = t
    return idx


def _build_column_index(table_obj: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {
        c.get("name"): c
        for c in (table_obj.get("columns_meta") or [])
        if c.get("name")
    }


# ─── Technique 1: Declared FKs ───────────────────────────────────────────────

def _add_declared_fk_edges(
    edges: Dict[str, Dict[str, Any]], tables_idx: Dict[str, Dict[str, Any]]
) -> None:
    count = 0
    for tk, t in tables_idx.items():
        for fk in t.get("foreign_keys") or []:
            col = fk.get("column")
            ref_schema = fk.get("ref_schema")
            ref_table = fk.get("ref_table")
            ref_col = fk.get("ref_column")
            if not (col and ref_schema and ref_table and ref_col):
                continue
            _add_edge(
                edges,
                from_table=tk,
                from_col=col,
                to_table=f"{ref_schema}.{ref_table}",
                to_col=ref_col,
                edge_type="declared_fk",
                confidence=1.0,
                evidence={"constraint": fk.get("constraint")},
            )
            count += 1
    logger.info("Declared FK edges: %d", count)


# ─── Technique 2: Name-based matching ────────────────────────────────────────

def _infer_name_based_edges(
    edges: Dict[str, Dict[str, Any]], tables_idx: Dict[str, Dict[str, Any]]
) -> None:
    pk_map: Dict[str, List[Tuple[str, str]]] = {}
    for tk, t in tables_idx.items():
        pk_cols = t.get("primary_key") or []
        if not pk_cols:
            continue
        col_idx = _build_column_index(t)
        pks = [(pk, col_type_key(col_idx[pk])) for pk in pk_cols if pk in col_idx]
        if pks:
            pk_map[tk] = pks

    start = len(edges)
    for child_tk, child in tables_idx.items():
        child_cols = _build_column_index(child)
        for child_col, child_cm in child_cols.items():
            ctype = col_type_key(child_cm)
            if ctype in {"timestamp", "date", "text", "bool"}:
                continue
            for parent_tk, parent_pks in pk_map.items():
                if parent_tk == child_tk:
                    continue
                for pk_col, pk_type in parent_pks:
                    if child_col == pk_col and ctype == pk_type:
                        _add_edge(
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
    logger.info("Name-based inferred edges: %d", len(edges) - start)


# ─── Technique 3: Pattern/fuzzy matching ─────────────────────────────────────

def _infer_pattern_edges(
    edges: Dict[str, Dict[str, Any]],
    tables_idx: Dict[str, Dict[str, Any]],
    min_similarity: float = 0.84,
) -> None:
    pk_catalog: List[Dict[str, Any]] = []
    for parent_tk, parent in tables_idx.items():
        pk_cols = parent.get("primary_key") or []
        if not pk_cols:
            continue
        parent_col_idx = _build_column_index(parent)
        parent_table_token = normalize_name(parent_tk.split(".", 1)[1])
        for pk in pk_cols:
            cm = parent_col_idx.get(pk)
            if not cm:
                continue
            pk_catalog.append(
                {
                    "parent_table": parent_tk,
                    "parent_table_token": parent_table_token,
                    "pk_col": pk,
                    "pk_norm": normalize_name(pk),
                    "pk_tokens": set(tokenize(pk)),
                    "pk_type": col_type_key(cm),
                }
            )

    start = len(edges)
    for child_tk, child in tables_idx.items():
        child_cols = _build_column_index(child)
        child_table_name = child_tk.split(".", 1)[1]
        child_table_tokens = set(tokenize(child_table_name))

        for child_col, child_cm in child_cols.items():
            ctype = col_type_key(child_cm)
            if ctype in {"timestamp", "date", "bool"}:
                continue
            child_norm = normalize_name(child_col)
            child_tokens = set(tokenize(child_col))

            for pkinfo in pk_catalog:
                parent_tk = pkinfo["parent_table"]
                if parent_tk == child_tk or ctype != pkinfo["pk_type"]:
                    continue

                sim = similarity(child_norm, pkinfo["pk_norm"])
                token_bonus = 0.0
                if pkinfo["parent_table_token"] and pkinfo["parent_table_token"] in child_norm:
                    token_bonus += 0.06
                shared = len(child_tokens.intersection(pkinfo["pk_tokens"]))
                if shared > 0:
                    token_bonus += min(0.06, 0.02 * shared)
                if (
                    pkinfo["parent_table_token"] in child_tokens
                    and len(child_tokens.intersection(child_table_tokens)) > 0
                ):
                    token_bonus += 0.04

                score = sim + token_bonus
                if score >= min_similarity:
                    conf = min(0.88, max(0.72, score))
                    _add_edge(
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
    logger.info("Pattern/fuzzy inferred edges: %d", len(edges) - start)


# ─── Technique 4: Data-level validation ──────────────────────────────────────

def _validate_edge_overlap(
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
    def qi(n: str) -> str:
        return '"' + n.replace('"', '""') + '"'

    sql = f"""
      WITH child_vals AS (
        SELECT {qi(child_col)} AS v
        FROM {qi(child_schema)}.{qi(child_table)}
        WHERE {qi(child_col)} IS NOT NULL
        LIMIT {int(sample_rows)}
      ),
      distinct_vals AS (
        SELECT DISTINCT v FROM child_vals LIMIT {int(max_distinct)}
      )
      SELECT
        (SELECT COUNT(*) FROM distinct_vals) AS distinct_child,
        (SELECT COUNT(*) FROM distinct_vals dv
          WHERE EXISTS (
            SELECT 1 FROM {qi(parent_schema)}.{qi(parent_table)} p
            WHERE p.{qi(parent_pk)} = dv.v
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


def _apply_data_validation(
    edges: Dict[str, Dict[str, Any]],
    tables_idx: Dict[str, Dict[str, Any]],
    conn,
    max_distinct: int = 20000,
    sample_rows: int = 200000,
    min_ratio_accept: float = 0.90,
    min_ratio_upgrade: float = 0.97,
    log_every_n: int = 10,
    max_candidates: int = 500,
    per_query_timeout_ms: int = 3000,
    max_wall_seconds: float = 60.0,
) -> None:
    import time

    candidates_all = [
        eid
        for eid, e in edges.items()
        if e["type"] != "declared_fk"
        and e["to_column"] in (tables_idx.get(e["to_table"], {}).get("primary_key") or [])
    ]
    # Prioritize higher-confidence inferred edges first
    candidates_all.sort(key=lambda eid: -edges[eid]["confidence"])
    total_cand = len(candidates_all)
    candidates = candidates_all[:max_candidates]
    skipped_cap = total_cand - len(candidates)
    logger.info(
        "Data validation: %d candidate edges (%d after cap=%d)",
        total_cand, len(candidates), max_candidates,
    )
    if not candidates:
        return

    prev_autocommit = getattr(conn, "autocommit", False)
    try:
        conn.autocommit = True
    except Exception:
        pass

    cur = conn.cursor()
    upgraded = bumped = downgraded = errors = timed_out = skipped_wall = 0
    t_start = time.monotonic()

    try:
        try:
            cur.execute(f"SET statement_timeout = {int(per_query_timeout_ms)}")
        except Exception as exc:
            logger.warning("Could not set statement_timeout: %s", exc)

        for i, eid in enumerate(candidates, start=1):
            if time.monotonic() - t_start > max_wall_seconds:
                skipped_wall = len(candidates) - (i - 1)
                logger.warning(
                    "Validation wall-clock cap hit at %d/%d — skipping remaining %d",
                    i - 1, len(candidates), skipped_wall,
                )
                break

            e = edges[eid]
            child_schema, child_table = e["from_table"].split(".", 1)
            parent_schema, parent_table = e["to_table"].split(".", 1)

            if i % log_every_n == 0 or i == 1:
                logger.info(
                    "[VALIDATE %d/%d] %s.%s -> %s.%s (conf=%.2f)",
                    i, len(candidates),
                    e["from_table"], e["from_column"],
                    e["to_table"], e["to_column"],
                    e["confidence"],
                )

            try:
                stats = _validate_edge_overlap(
                    cur,
                    child_schema, child_table, e["from_column"],
                    parent_schema, parent_table, e["to_column"],
                    max_distinct=max_distinct, sample_rows=sample_rows,
                )
            except Exception as exc:
                msg = str(exc)
                is_timeout = "statement timeout" in msg.lower() or "canceling statement" in msg.lower()
                if is_timeout:
                    timed_out += 1
                    e["evidence"]["data_validation_timeout"] = True
                else:
                    errors += 1
                    e["evidence"]["data_validation_error"] = msg
                continue

            ratio = float(stats["overlap_ratio"])
            e["evidence"]["data_validation"] = stats

            if ratio >= min_ratio_upgrade:
                e["type"] = "inferred_data_match"
                e["confidence"] = 0.95
                upgraded += 1
            elif ratio >= min_ratio_accept:
                e["confidence"] = round(min(0.93, e["confidence"] + 0.04), 4)
                bumped += 1
            else:
                e["confidence"] = round(min(e["confidence"], 0.60 + 0.30 * ratio), 4)
                downgraded += 1

    finally:
        try:
            cur.execute("SET statement_timeout = 0")
        except Exception:
            pass
        cur.close()
        try:
            conn.autocommit = prev_autocommit
        except Exception:
            pass

    logger.info(
        "Validation done: upgraded=%d bumped=%d downgraded=%d timed_out=%d errors=%d skipped_cap=%d skipped_wall=%d elapsed=%.1fs",
        upgraded, bumped, downgraded, timed_out, errors,
        skipped_cap, skipped_wall, time.monotonic() - t_start,
    )


# ─── Public API ───────────────────────────────────────────────────────────────

INFERENCE_MODES = ("declared_only", "inferred", "validated")


def infer_relationships(
    tables: List[Dict[str, Any]],
    mode: str = "inferred",
    conn=None,
    min_similarity: float = 0.84,
    max_distinct: int = 20000,
    sample_rows: int = 200000,
) -> Dict[str, Any]:
    """
    Return a relationship graph for the given tables.

    Mode controls how relationships are discovered:

      "declared_only" — Step 1 only: use FK constraints already declared in
                        PostgreSQL.  Fast and exact, but returns nothing if the
                        DB has no FK constraints defined.

      "inferred"      — Steps 1-3: declared FKs + name-based column matching +
                        fuzzy/pattern matching.  Works even when the DB has zero
                        declared constraints.  No DB queries beyond what
                        introspection already ran.  (default)

      "validated"     — Steps 1-4: everything above, then each candidate edge is
                        confirmed by sampling actual row values and checking
                        overlap between the child column and the parent PK.
                        Requires ``conn`` (a live psycopg2/pg8000 connection).
                        Slowest but highest-confidence results.

    Args:
        tables:         Output of schema.introspect_schema().
        mode:           One of "declared_only" | "inferred" | "validated".
        conn:           DB connection — only required for mode="validated".
        min_similarity: Min fuzzy score for pattern matching (mode inferred/validated).
        max_distinct:   Max distinct values sampled per edge (mode validated).
        sample_rows:    Max rows sampled per edge (mode validated).

    Returns:
        {nodes, edges, adjacency}
    """
    if mode not in INFERENCE_MODES:
        raise ValueError(f"mode must be one of {INFERENCE_MODES}, got {mode!r}")
    if mode == "validated" and conn is None:
        raise ValueError("mode='validated' requires a live DB connection (conn=)")

    tables_idx = _build_table_index(tables)
    edges: Dict[str, Dict[str, Any]] = {}

    logger.info("Relationship inference mode: %s", mode)

    logger.info("Step 1: Declared FK edges...")
    _add_declared_fk_edges(edges, tables_idx)

    if mode == "declared_only":
        logger.info("Mode=declared_only — skipping inference steps.")
    else:
        logger.info("Step 2: Name-based matching...")
        _infer_name_based_edges(edges, tables_idx)

        logger.info("Step 3: Pattern/fuzzy matching (min_similarity=%.2f)...", min_similarity)
        _infer_pattern_edges(edges, tables_idx, min_similarity=min_similarity)

    if mode == "validated":
        logger.info("Step 4: Data-level validation...")
        _apply_data_validation(
            edges,
            tables_idx,
            conn,
            max_distinct=max_distinct,
            sample_rows=sample_rows,
        )
    else:
        logger.info("Step 4: Data-level validation skipped (mode=%s).", mode)

    # Build final graph payload
    nodes = set()
    for e in edges.values():
        nodes.add(e["from_table"])
        nodes.add(e["to_table"])

    out_adj: Dict[str, List[str]] = {n: [] for n in nodes}
    in_adj: Dict[str, List[str]] = {n: [] for n in nodes}
    for e in edges.values():
        eid = _edge_id(e["from_table"], e["from_column"], e["to_table"], e["to_column"])
        out_adj[e["from_table"]].append(eid)
        in_adj[e["to_table"]].append(eid)

    return {
        "nodes": sorted(nodes),
        "edges": list(edges.values()),
        "adjacency": {"out": out_adj, "in": in_adj},
    }
