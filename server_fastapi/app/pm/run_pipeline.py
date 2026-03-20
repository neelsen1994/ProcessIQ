"""
Full process mining pipeline: DB → event log → process graphs.

This is the entry point for a complete run against the live database.
It does three things in sequence:

  1. BUILD event log  — queries the DB for a chosen perspective
                        (case_id_column + activity_tables from perspectives.json),
                        unions all timestamp columns into a standard
                        case/activity/timestamp DataFrame, and saves it to
                        event_log.csv.gz for offline reuse.

  2. DISCOVER graphs  — runs pm4py's heuristics miner on the event log and
                        saves heuristics_net.png + heuristics_net_stats.json.

  3. CACHE output     — writes everything under --output so tune_process_map.py
                        can iterate on graph parameters without re-querying the DB.

Run this script once per perspective.  Afterwards use tune_process_map.py to
experiment with graph parameters without touching the database.

Usage
-----
# Minimal (uses env vars for DB credentials):
    conda run -n fastapi python -m app.pm.run_pipeline \\
        --artifacts /path/to/run_id \\
        --perspective projektnr \\
        --output /path/to/run_id/projektnr

# All perspectives in a loop:
    for P in projektnr rgnr adnr; do
        conda run -n fastapi python -m app.pm.run_pipeline \\
            --artifacts /path/to/run_id \\
            --perspective $P \\
            --output /path/to/run_id/$P
    done

Parameters
----------
--artifacts   Directory containing perspectives.json (produced by the DB scan step).
--perspective case_id_column value from perspectives.json, e.g. projektnr, rgnr, adnr.
--output      Directory where PNG, stats JSON, and event_log.csv.gz are written.
--max-cases   Cap on number of cases loaded (default 5000, increase for full analysis).
--host/--port/--dbname/--user/--password  DB credentials (default: env vars or hardcoded dev values).
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

import pandas as pd
import psycopg2

logger = logging.getLogger(__name__)

# ─── Activities to EXCLUDE — generic noise with no business meaning ────────────
_EXCLUDE_ACTIVITY_PREFIXES = (
    "Recorded",
    "Letzterg",
    "Bewertung",
    "Kundeseit",
    "Wartungvon",
    "Wartungbis",
    "Maxbis",
    "Modiat",       # DB last-modified timestamp — not a business event
    "Gewaehrfaellig",  # Warranty due date — rarely actionable in process view
    "Geplant",      # Scheduled-date variants (Geplant, Geplant1 … Geplant5)
)


def _is_noise(activity: str) -> bool:
    return any(activity.startswith(p) for p in _EXCLUDE_ACTIVITY_PREFIXES)


# ─── German → English activity label translations ─────────────────────────────
_ACTIVITY_RENAME: dict[str, str] = {
    "Ausfuehrung": "Work Performed",
    "Faellig":     "Invoice Due",
}


# ─── SQL quoting ──────────────────────────────────────────────────────────────

def _q(name: str) -> str:
    """Quote a PostgreSQL identifier."""
    return f'"{name}"'


# ─── Event log assembly ───────────────────────────────────────────────────────

def build_event_log(
    conn,
    perspective: Dict[str, Any],
    extra_tables: Optional[List[Dict[str, Any]]] = None,
    min_events_per_case: int = 2,
    max_cases: int = 5000,
) -> pd.DataFrame:
    """
    Build a pm4py-compatible event log DataFrame for a given perspective.

    Args:
        conn:             Live DB connection.
        perspective:      Perspective dict from perspectives.json.
        extra_tables:     Additional tables not in the perspective's activity_tables,
                          specified as:
                          [{"table": "public.kd", "case_id_column": "projektnummer",
                            "events": [{"activity": "Order Created", "timestamp_column": "Auftragsdatum"}]}]
                          The case_id_column here is the alias column in that table.
        min_events_per_case: Drop traces shorter than this.
        max_cases:        Cap number of cases for discovery speed.

    Returns columns: case:concept:name, concept:name, time:timestamp
    """
    case_col = perspective["case_id_column"]
    frames: List[pd.DataFrame] = []

    cur = conn.cursor()

    # Build unified list: (schema, table, case_id_col_in_table, events)
    # Each activity_table may carry its own "case_id_column" (the exact column name
    # in that table) when the perspective scanner grouped variants like Projektnr /
    # projektnummer / projekt under one normalised key.  Fall back to the
    # perspective-level case_col when the field is absent (old perspectives.json).
    table_specs = []
    for at in perspective["activity_tables"]:
        schema, table = at["table"].split(".", 1)
        id_col = at.get("case_id_column") or case_col
        table_specs.append((schema, table, id_col, at["events"]))
    for at in (extra_tables or []):
        schema, table = at["table"].split(".", 1)
        alias_col = at.get("case_id_column", case_col)
        table_specs.append((schema, table, alias_col, at["events"]))

    for schema, table, id_col, events in table_specs:
        for ev in events:
            activity = ev["activity"]
            ts_col   = ev["timestamp_column"]

            if _is_noise(activity):
                continue
            activity = _ACTIVITY_RENAME.get(activity, activity)

            sql = f"""
                SELECT
                    TRIM({_q(id_col)}::text)       AS "case:concept:name",
                    %s                              AS "concept:name",
                    {_q(ts_col)}::timestamptz       AS "time:timestamp"
                FROM {_q(schema)}.{_q(table)}
                WHERE {_q(id_col)} IS NOT NULL
                  AND {_q(id_col)}::text != ''
                  AND {_q(ts_col)}        IS NOT NULL
                LIMIT 500000
            """
            try:
                cur.execute(sql, (activity,))
                rows = cur.fetchall()
                if rows:
                    df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "time:timestamp"])
                    frames.append(df)
                    logger.info("  %s.%s → '%s': %d events", table, ts_col, activity, len(rows))
            except Exception as exc:
                logger.warning("  SKIP %s.%s (%s): %s", table, ts_col, activity, exc)
                conn.rollback()

    cur.close()

    if not frames:
        raise ValueError(f"No events found for perspective '{case_col}'")

    log = pd.concat(frames, ignore_index=True)
    log["time:timestamp"] = pd.to_datetime(log["time:timestamp"], utc=True)
    log = log.sort_values(["case:concept:name", "time:timestamp"]).reset_index(drop=True)

    # Drop cases with fewer than min_events_per_case events (noise traces)
    case_counts = log["case:concept:name"].value_counts()
    valid_cases = case_counts[case_counts >= min_events_per_case].index
    log = log[log["case:concept:name"].isin(valid_cases)]

    # Cap number of cases to keep discovery fast
    if log["case:concept:name"].nunique() > max_cases:
        top_cases = (
            log.groupby("case:concept:name").size()
            .nlargest(max_cases).index
        )
        log = log[log["case:concept:name"].isin(top_cases)]

    logger.info(
        "Event log: %d events, %d cases, %d distinct activities",
        len(log), log["case:concept:name"].nunique(), log["concept:name"].nunique()
    )
    return log


# ─── DFG filtering helpers ────────────────────────────────────────────────────

def _filter_dfg(
    dfg: Dict[tuple, int],
    activity_counts: Dict[str, int],
    min_activity_pct: float = 0.01,
    top_n_edges: int = 5,
    min_edge_pct_of_source: float = 0.05,
    min_edge_count: int = 0,
) -> Dict[tuple, int]:
    """
    Filter a DFG to remove noise:

    1. Drop activities whose frequency < min_activity_pct * max_activity_count
    2. Drop edges with absolute count < min_edge_count
    3. For each source activity, keep only top_n_edges outgoing edges
    4. Drop edges whose count < min_edge_pct_of_source * max_outgoing_edge_from_that_source
    """
    # Step 1: drop low-frequency activities
    max_act = max(activity_counts.values(), default=1)
    min_act_threshold = max_act * min_activity_pct
    keep_activities = {a for a, c in activity_counts.items() if c >= min_act_threshold}

    filtered = {(s, t): c for (s, t), c in dfg.items()
                if s in keep_activities and t in keep_activities}

    # Step 2: absolute minimum edge count
    if min_edge_count > 0:
        filtered = {e: c for e, c in filtered.items() if c >= min_edge_count}

    # Step 3 & 4: per-source top-N and relative threshold
    from collections import defaultdict
    outgoing: Dict[str, List[tuple]] = defaultdict(list)
    for (s, t), c in filtered.items():
        outgoing[s].append(((s, t), c))

    kept = {}
    for _, edges in outgoing.items():
        edges_sorted = sorted(edges, key=lambda x: x[1], reverse=True)
        top_edges = edges_sorted[:top_n_edges]
        max_c = top_edges[0][1] if top_edges else 1
        threshold = max_c * min_edge_pct_of_source
        for edge, c in top_edges:
            if c >= threshold:
                kept[edge] = c

    return kept


# ─── pm4py discovery ─────────────────────────────────────────────────────────

def discover_heuristics_net(log_df: pd.DataFrame, output_dir: str = ".") -> str:
    """
    Run pm4py heuristics miner and save:
      - heuristics_net.png
      - heuristics_net_stats.json

    Returns path to the PNG.
    """
    import os
    import pm4py

    os.makedirs(output_dir, exist_ok=True)

    event_log = pm4py.format_dataframe(
        log_df,
        case_id="case:concept:name",
        activity_key="concept:name",
        timestamp_key="time:timestamp",
    )

    # Discover heuristics net
    heu_net = pm4py.discover_heuristics_net(event_log)

    # Save PNG
    png_path = os.path.join(output_dir, "heuristics_net.png")
    pm4py.save_vis_heuristics_net(heu_net, png_path)

    # Basic stats
    activities = log_df["concept:name"].value_counts().to_dict()
    case_lengths = log_df.groupby("case:concept:name").size()
    stats = {
        "total_events":      int(len(log_df)),
        "total_cases":       int(log_df["case:concept:name"].nunique()),
        "distinct_activities": int(log_df["concept:name"].nunique()),
        "activity_frequency": {k: int(v) for k, v in activities.items()},
        "case_length_stats": {
            "min":    int(case_lengths.min()),
            "max":    int(case_lengths.max()),
            "mean":   round(float(case_lengths.mean()), 2),
            "median": float(case_lengths.median()),
        },
    }

    stats_path = os.path.join(output_dir, "heuristics_net_stats.json")
    with open(stats_path, "w") as f:
        json.dump(stats, f, indent=2)

    logger.info("Heuristics net saved to %s", png_path)
    return png_path


def discover_process_map(
    log_df: pd.DataFrame,
    output_dir: str = ".",
    min_activity_pct: float = 0.01,
    top_n_edges: int = 5,
    min_edge_pct_of_source: float = 0.10,
    min_edge_count: int = 0,
    pct_view: bool = False,
) -> str:
    """
    Build a clean, filtered Directly-Follows Graph (DFG) process map:
      - Drops activities with frequency < min_activity_pct of the most common activity
      - Per source node: keeps only top_n_edges outgoing transitions
      - Drops edges whose count < min_edge_pct_of_source * the dominant outgoing edge from that source
        (e.g. 0.10 means: if dominant edge = 1000, drop any edge below 100)
      - Same relative threshold applied to START and END node connections
      - Edge thickness and label are proportional to transition frequency

    Saves: process_map.png, process_map_stats.json
    Returns path to the PNG.
    """
    import os
    import pm4py
    from pm4py.visualization.dfg import visualizer as dfg_vis
    from pm4py.visualization.dfg.variants.frequency import Parameters

    os.makedirs(output_dir, exist_ok=True)

    # Pass 1: discover DFG on full log to get raw counts
    event_log_full = pm4py.format_dataframe(
        log_df,
        case_id="case:concept:name",
        activity_key="concept:name",
        timestamp_key="time:timestamp",
    )
    dfg, start_activities, end_activities = pm4py.discover_dfg(event_log_full)
    activity_counts = dict(log_df["concept:name"].value_counts())

    # Remove self-loops — artifact of recurring activities, not real transitions
    dfg = {(s, t): c for (s, t), c in dfg.items() if s != t}

    # Derive absolute floor from number of cases: keep edges seen in >= 1% of cases
    n_cases = log_df["case:concept:name"].nunique()
    effective_min_edge = max(min_edge_count, int(n_cases * 0.01))

    # Apply noise filter to get kept activities
    dfg_filtered = _filter_dfg(
        dfg,
        activity_counts,
        min_activity_pct=min_activity_pct,
        top_n_edges=top_n_edges,
        min_edge_pct_of_source=min_edge_pct_of_source,
        min_edge_count=effective_min_edge,
    )
    kept_activities = {a for (s, t) in dfg_filtered for a in (s, t)}

    # Filter start/end: same relative threshold — drop rare entry/exit points
    max_start = max(start_activities.values(), default=1)
    start_filtered = {a: c for a, c in start_activities.items()
                      if a in kept_activities and c >= max_start * min_edge_pct_of_source}

    max_end = max(end_activities.values(), default=1)
    end_filtered = {a: c for a, c in end_activities.items()
                    if a in kept_activities and c >= max_end * min_edge_pct_of_source}

    # Pass 2: re-format log with ONLY kept activities so pm4py renders no orphan nodes
    log_filtered = log_df[log_df["concept:name"].isin(kept_activities)].copy()
    event_log = pm4py.format_dataframe(
        log_filtered,
        case_id="case:concept:name",
        activity_key="concept:name",
        timestamp_key="time:timestamp",
    )

    logger.info(
        "DFG filtered: %d → %d edges, %d activities kept",
        len(dfg), len(dfg_filtered), len(kept_activities),
    )

    # Only pass counts for kept activities — prevents pm4py rendering orphan nodes
    activity_counts_filtered = {a: c for a, c in activity_counts.items() if a in kept_activities}

    # Percentage view: for each edge (a→b), count how many DISTINCT cases include that
    # transition at least once, then express as % of total cases.  This gives real 0-100
    # percentages — e.g. "42" means 42% of cases go through this edge at some point.
    # (Simply dividing total-transition-counts by n_cases is wrong because one case can
    # repeat the same transition many times, producing values > 100%.)
    dfg_render = dfg_filtered
    acts_render = activity_counts_filtered
    start_render = start_filtered
    end_render   = end_filtered
    if pct_view:
        # Build per-case edge sets from the filtered log
        from collections import defaultdict
        case_edge_sets: dict = defaultdict(set)
        case_act_sets:  dict = defaultdict(set)
        case_start_acts: dict = {}
        case_end_acts:   dict = {}

        for case_id, grp in log_filtered.groupby("case:concept:name"):
            acts_seq = grp.sort_values("time:timestamp")["concept:name"].tolist()
            case_act_sets[case_id].update(acts_seq)
            for a, b in zip(acts_seq[:-1], acts_seq[1:]):
                if a != b:
                    case_edge_sets[case_id].add((a, b))
            if acts_seq:
                case_start_acts[case_id] = acts_seq[0]
                case_end_acts[case_id]   = acts_seq[-1]

        # Count distinct cases that include each edge / activity
        edge_case_counts: dict = defaultdict(int)
        for edges in case_edge_sets.values():
            for e in edges:
                edge_case_counts[e] += 1

        act_case_counts: dict = defaultdict(int)
        for acts in case_act_sets.values():
            for a in acts:
                act_case_counts[a] += 1

        start_case_counts: dict = defaultdict(int)
        for a in case_start_acts.values():
            start_case_counts[a] += 1

        end_case_counts: dict = defaultdict(int)
        for a in case_end_acts.values():
            end_case_counts[a] += 1

        # Convert to integer percentages (0-100); keep edge structure from dfg_filtered
        dfg_render   = {k: max(1, round(edge_case_counts.get(k, 0) * 100 / n_cases))
                        for k in dfg_filtered}
        acts_render  = {a: max(1, round(act_case_counts.get(a, 0) * 100 / n_cases))
                        for a in activity_counts_filtered}
        start_render = {a: max(1, round(start_case_counts.get(a, 0) * 100 / n_cases))
                        for a in start_filtered}
        end_render   = {a: max(1, round(end_case_counts.get(a, 0) * 100 / n_cases))
                        for a in end_filtered}

    # Visualize with frequency (edge thickness ∝ count; labels show % when pct_view=True)
    gviz = dfg_vis.apply(
        dfg_render,
        log=event_log,
        variant=dfg_vis.Variants.FREQUENCY,
        activities_count=acts_render,
        parameters={
            Parameters.START_ACTIVITIES: start_render,
            Parameters.END_ACTIVITIES:   end_render,
            "format": "png",
            "bgcolor": "white",
        },
    )

    png_suffix = "_pct.png" if pct_view else ".png"
    png_path = os.path.join(output_dir, "process_map" + png_suffix)
    dfg_vis.save(gviz, png_path)

    # Stats — always include both raw counts and case-level percentages
    case_lengths = log_df.groupby("case:concept:name").size()

    # Compute case-level edge percentages for stats (reuse edge_case_counts if pct_view
    # already computed it; otherwise compute fresh from log_filtered)
    if not pct_view:
        from collections import defaultdict as _dd
        _edge_case: dict = _dd(int)
        for _cid, _grp in log_filtered.groupby("case:concept:name"):
            _seq = _grp.sort_values("time:timestamp")["concept:name"].tolist()
            for _e in set(zip(_seq[:-1], _seq[1:])):
                if _e[0] != _e[1]:
                    _edge_case[_e] += 1
        edge_case_counts = _edge_case  # type: ignore[assignment]

    if pct_view:
        logger.info(
            "Pct-view edge labels (case %%): %s",
            {f"{s}→{t}": v for (s, t), v in
             sorted(dfg_render.items(), key=lambda x: x[1], reverse=True)[:5]},
        )

    stats = {
        "total_events":        int(len(log_df)),
        "total_cases":         int(log_df["case:concept:name"].nunique()),
        "pct_view":            pct_view,
        "activities_kept":     sorted(kept_activities),
        "activities_dropped":  sorted(set(activity_counts) - kept_activities),
        "edges_before_filter": len(dfg),
        "edges_after_filter":  len(dfg_filtered),
        "top_transitions": [
            {
                "from": s, "to": t,
                "count": int(c),
                "cases_with_edge": int(edge_case_counts.get((s, t), 0)),
                "pct_of_cases": round(edge_case_counts.get((s, t), 0) * 100 / n_cases, 1),
            }
            for (s, t), c in sorted(dfg_filtered.items(), key=lambda x: x[1], reverse=True)[:20]
        ],
        "case_length_stats": {
            "min":    int(case_lengths.min()),
            "max":    int(case_lengths.max()),
            "mean":   round(float(case_lengths.mean()), 2),
            "median": float(case_lengths.median()),
        },
    }

    stats_suffix = "_pct_stats.json" if pct_view else "_stats.json"
    stats_path = os.path.join(output_dir, "process_map" + stats_suffix)
    with open(stats_path, "w") as f:
        json.dump(stats, f, indent=2)

    logger.info("Process map saved to %s", png_path)
    return png_path


# ─── CLI entry point ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse, os, sys

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(
        description="Full pipeline: DB → event log → heuristics net (run once per perspective).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--artifacts", required=True, help="Path to run artifact dir")
    parser.add_argument("--perspective", default="ExterneNr", help="case_id_column to use")
    parser.add_argument("--output",   default=".", help="Output directory for PNG + stats")
    parser.add_argument("--host",     default=os.getenv("DB_HOST", "141.79.71.206"))
    parser.add_argument("--port",     default=int(os.getenv("DB_PORT", "5433")), type=int)
    parser.add_argument("--dbname",   default=os.getenv("DB_NAME", "kotyza"))
    parser.add_argument("--user",     default=os.getenv("DB_USER", "dsen1"))
    parser.add_argument("--password", default=os.getenv("DB_PASSWORD", "DsEn1_dev_KINCHI"))
    parser.add_argument("--max-cases", default=5000, type=int)
    args = parser.parse_args()

    # Load perspectives artifact
    with open(os.path.join(args.artifacts, "perspectives.json")) as f:
        perspectives = json.load(f)

    persp = next(
        (p for p in perspectives if p["case_id_column"] == args.perspective),
        None,
    )
    if persp is None:
        available = [p["case_id_column"] for p in perspectives]
        print(f"ERROR: perspective '{args.perspective}' not found. Available: {available}")
        sys.exit(1)

    print(f"\nPerspective : {persp['perspective_id']} ({persp['label']})")
    print(f"case_id     : {persp['case_id_column']}")
    print(f"Coverage    : {persp['coverage']} tables")
    print(f"Activities  : {sum(len(at['events']) for at in persp['activity_tables'])} candidate events")
    print()

    conn = psycopg2.connect(
        host=args.host, port=args.port, dbname=args.dbname,
        user=args.user, password=args.password,
    )

    try:
        log_df = build_event_log(conn, persp, max_cases=args.max_cases)
    finally:
        conn.close()

    print(f"\nEvent log summary:")
    print(f"  Cases      : {log_df['case:concept:name'].nunique()}")
    print(f"  Events     : {len(log_df)}")
    print(f"  Activities : {log_df['concept:name'].nunique()}")
    print(f"\n  Activity breakdown:")
    for act, cnt in log_df["concept:name"].value_counts().items():
        print(f"    {cnt:6d}  {act}")

    # Cache event log as CSV so tune_process_map.py can reload without DB
    csv_path = os.path.join(args.output, "event_log.csv.gz")
    os.makedirs(args.output, exist_ok=True)
    log_df.to_csv(csv_path, index=False)
    print(f"Event log cached : {csv_path}")

    print(f"\nDiscovering heuristics net ...")
    png_path = discover_heuristics_net(log_df, output_dir=args.output)

    stats_path = png_path.replace(".png", "_stats.json")
    with open(stats_path) as f:
        stats = json.load(f)

    print(f"\nStats saved : {stats_path}")
    print(f"PNG saved   : {png_path}")
    print(f"\nCase length: min={stats['case_length_stats']['min']}  "
          f"max={stats['case_length_stats']['max']}  "
          f"mean={stats['case_length_stats']['mean']}")
