"""
Parameter tuner for process graph discovery — no DB connection required.

Use this script AFTER run_pipeline.py has already built and cached the event log
(event_log.csv.gz).  It lets you re-run graph discovery with different parameters
instantly, without re-querying the database.

Two discovery modes are available:

  dfg         Filtered Directly-Follows Graph.  Fast, fully controllable noise
              filters.  Good for exploring which activities and transitions matter.
              Outputs: process_map.png, process_map_stats.json

  heuristics  pm4py heuristics miner.  More sophisticated causal reasoning;
              dependency_threshold is the main noise knob.
              Outputs: heuristics_net.png, heuristics_net_stats.json

Each run saves into a subfolder whose name encodes the parameters used
(e.g. tune/dfg__act0.05__top3__edge0.2__cnt0/) so all experiments are preserved
and easy to compare side-by-side.

Typical workflow
----------------
  # Step 1 — run once to build the event log and baseline graph:
    conda run -n fastapi python -m app.pm.run_pipeline \\
        --artifacts /path/to/run_id \\
        --perspective projektnr \\
        --output /path/to/run_id/projektnr

  # Step 2 — iterate on parameters without touching the DB:
    conda run -n fastapi python -m app.pm.tune_process_map \\
        --log /path/to/run_id/projektnr/event_log.csv.gz \\
        --mode dfg \\
        --min-activity-pct 0.05 --top-n-edges 3 --min-edge-pct 0.20

    conda run -n fastapi python -m app.pm.tune_process_map \\
        --log /path/to/run_id/projektnr/event_log.csv.gz \\
        --mode heuristics \\
        --dependency-threshold 0.8 --min-dfg-occurrences 5

Parameters — DFG mode
---------------------
  --min-activity-pct   Drop activities whose count < X * max_activity_count.
                       Higher = fewer nodes.  Range 0–1, default 0.01.
  --top-n-edges        Per source node: keep only the top N outgoing arcs.
                       Lower = simpler graph.  Default 5.
  --min-edge-pct       Drop arcs whose count < X * dominant arc from that source.
                       Higher = only strong transitions survive.  Default 0.10.
  --min-edge-count     Absolute floor on arc count (0 = auto: 1%% of cases).

Parameters — Heuristics mode
-----------------------------
  --dependency-threshold   Main noise knob (0–1, default 0.5).
                           Higher = fewer arcs, cleaner graph.
  --and-threshold          AND-split/join detection sensitivity (default 0.65).
  --min-act-count          Min activity occurrences to include (default 1).
  --min-dfg-occurrences    Min DFG edge occurrences to consider (default 1).
  --loop-two-thresh        Length-2 loop detection threshold (default 0.5).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

import pandas as pd

logger = logging.getLogger(__name__)


# ─── helpers ──────────────────────────────────────────────────────────────────

def _slug(args: argparse.Namespace, mode: str) -> str:
    """Build a directory name that encodes the parameter values used."""
    if mode == "dfg":
        return (
            f"dfg"
            f"__act{args.min_activity_pct}"
            f"__top{args.top_n_edges}"
            f"__edge{args.min_edge_pct}"
            f"__cnt{args.min_edge_count}"
        )
    else:
        return (
            f"heu"
            f"__dep{args.dependency_threshold}"
            f"__and{args.and_threshold}"
            f"__minact{args.min_act_count}"
            f"__mindfg{args.min_dfg_occurrences}"
            f"__loop{args.loop_two_thresh}"
        )


def _print_stats(stats: dict) -> None:
    print(f"  Cases      : {stats['total_cases']}")
    print(f"  Events     : {stats['total_events']}")
    if "activities_kept" in stats:
        print(f"  Activities : {len(stats['activities_kept'])} kept, "
              f"{len(stats['activities_dropped'])} dropped")
        print(f"  Edges      : {stats['edges_before_filter']} → {stats['edges_after_filter']}")
        print(f"  Top transitions:")
        for t in stats["top_transitions"][:10]:
            print(f"    {t['count']:6d}  {t['from']} → {t['to']}")
    else:
        print(f"  Activities : {stats['distinct_activities']}")
    cl = stats["case_length_stats"]
    print(f"  Case length: min={cl['min']}  mean={cl['mean']}  max={cl['max']}")


# ─── DFG mode ─────────────────────────────────────────────────────────────────

def _run_dfg(log_df: pd.DataFrame, out_dir: str, args: argparse.Namespace) -> None:
    from app.pm.run_pipeline import discover_process_map

    pct_view = getattr(args, "pct_view", False)
    png = discover_process_map(
        log_df,
        output_dir=out_dir,
        min_activity_pct=args.min_activity_pct,
        top_n_edges=args.top_n_edges,
        min_edge_pct_of_source=args.min_edge_pct,
        min_edge_count=args.min_edge_count,
        pct_view=pct_view,
    )

    stats_suffix = "_pct_stats.json" if pct_view else "_stats.json"
    stats_path = os.path.join(out_dir, "process_map" + stats_suffix)
    with open(stats_path) as f:
        stats = json.load(f)

    print(f"\nPNG  : {png}")
    print(f"Stats: {stats_path}\n")
    _print_stats(stats)


# ─── Heuristics mode ──────────────────────────────────────────────────────────

def _run_heuristics(log_df: pd.DataFrame, out_dir: str, args: argparse.Namespace) -> None:
    import pm4py
    os.makedirs(out_dir, exist_ok=True)

    event_log = pm4py.format_dataframe(
        log_df,
        case_id="case:concept:name",
        activity_key="concept:name",
        timestamp_key="time:timestamp",
    )

    heu_net = pm4py.discover_heuristics_net(
        event_log,
        dependency_threshold=args.dependency_threshold,
        and_threshold=args.and_threshold,
        loop_two_threshold=args.loop_two_thresh,
        min_act_count=args.min_act_count,
        min_dfg_occurrences=args.min_dfg_occurrences,
    )

    png_path = os.path.join(out_dir, "heuristics_net.png")
    pm4py.save_vis_heuristics_net(heu_net, png_path)

    activities = log_df["concept:name"].value_counts().to_dict()
    case_lengths = log_df.groupby("case:concept:name").size()
    stats = {
        "total_events": int(len(log_df)),
        "total_cases": int(log_df["case:concept:name"].nunique()),
        "distinct_activities": int(log_df["concept:name"].nunique()),
        "activity_frequency": {k: int(v) for k, v in activities.items()},
        "case_length_stats": {
            "min": int(case_lengths.min()),
            "max": int(case_lengths.max()),
            "mean": round(float(case_lengths.mean()), 2),
            "median": float(case_lengths.median()),
        },
        "parameters_used": {
            "dependency_threshold": args.dependency_threshold,
            "and_threshold": args.and_threshold,
            "min_act_count": args.min_act_count,
            "min_dfg_occurrences": args.min_dfg_occurrences,
            "loop_two_thresh": args.loop_two_thresh,
        },
    }

    stats_path = os.path.join(out_dir, "heuristics_net_stats.json")
    with open(stats_path, "w") as f:
        json.dump(stats, f, indent=2)

    print(f"\nPNG  : {png_path}")
    print(f"Stats: {stats_path}\n")
    _print_stats(stats)


# ─── Variant analysis ─────────────────────────────────────────────────────────

def _run_variants(log_df: pd.DataFrame, out_dir: str, top_n: int = 20) -> None:
    """
    Discover process variants (unique activity sequences) and rank them by
    case frequency.  Saves variants.json and prints the top-N happy paths.

    The "happy path" is the most frequent variant — the sequence most customers
    actually follow end-to-end.
    """
    import pm4py

    event_log = pm4py.format_dataframe(
        log_df,
        case_id="case:concept:name",
        activity_key="concept:name",
        timestamp_key="time:timestamp",
    )

    variants_dict = pm4py.get_variants(event_log)  # {tuple_of_activities: count_or_list}
    n_cases = log_df["case:concept:name"].nunique()

    def _variant_count(v):
        """Handle both pm4py versions: count as int, or as list of case IDs."""
        return v if isinstance(v, int) else len(v)

    # Build sorted list: most frequent first
    variants_sorted = sorted(
        [
            {
                "rank":        i + 1,
                "activities":  list(variant),
                "case_count":  _variant_count(cases),
                "pct_cases":   round(_variant_count(cases) * 100 / n_cases, 1),
                "n_steps":     len(variant),
            }
            for i, (variant, cases) in enumerate(
                sorted(variants_dict.items(), key=lambda x: _variant_count(x[1]), reverse=True)
            )
        ],
        key=lambda x: x["rank"],
    )

    os.makedirs(out_dir, exist_ok=True)
    variants_path = os.path.join(out_dir, "variants.json")
    with open(variants_path, "w") as f:
        json.dump(variants_sorted, f, indent=2)

    total_variants = len(variants_sorted)
    # Coverage: what % of cases are covered by the top-N variants?
    top_variants = variants_sorted[:top_n]
    top_coverage = sum(v["pct_cases"] for v in top_variants)

    print(f"\nVariant analysis ({total_variants} unique traces):")
    print(f"  Top-{top_n} variants cover {top_coverage:.1f}% of all cases\n")
    print(f"  {'Rank':<5} {'Cases':>6} {'%Cases':>7}  {'Steps':>5}  Path")
    print(f"  {'-'*60}")
    for v in top_variants:
        path = " → ".join(v["activities"])
        # Truncate long paths for display
        if len(path) > 70:
            path = path[:67] + "..."
        print(f"  {v['rank']:<5} {v['case_count']:>6} {v['pct_cases']:>6.1f}%  {v['n_steps']:>5}  {path}")

    print(f"\n  Full list saved: {variants_path}")


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(
        description="Tune process map parameters without re-querying the DB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    parser.add_argument(
        "--log", required=True,
        help="Path to event_log.csv.gz (created by build_eventlog.py)",
    )
    parser.add_argument(
        "--mode", choices=["dfg", "heuristics"], default="dfg",
        help="dfg = filtered DFG process map (default);  heuristics = pm4py heuristics miner",
    )
    parser.add_argument(
        "--output", default=None,
        help="Output directory.  Defaults to <log_dir>/tune/<param-slug>/",
    )
    parser.add_argument(
        "--exclude-activities", default=None, metavar="A1,A2,...",
        help="Comma-separated list of activity names to drop before discovery.",
    )
    parser.add_argument(
        "--keep-activities", default=None, metavar="A1,A2,...",
        help="Comma-separated whitelist — only these activities are kept (overrides --exclude-activities).",
    )
    parser.add_argument(
        "--rename-activities", default=None, metavar="OLD:NEW,...",
        help="Comma-separated OLD:NEW pairs to rename activity labels before discovery "
             "(e.g. 'Ausfuehrung:Work Performed,Faellig:Invoice Due').",
    )
    parser.add_argument(
        "--pct-view", action="store_true", default=False,
        help="(DFG mode) Show edge labels as %% of cases instead of raw event counts.",
    )
    parser.add_argument(
        "--variants", action="store_true", default=False,
        help="After discovery, run variant analysis and show the top process paths.",
    )
    parser.add_argument(
        "--top-variants", type=int, default=20, metavar="N",
        help="Number of top variants to display (default: 20).",
    )

    # ── DFG parameters ────────────────────────────────────────────────────────
    dfg = parser.add_argument_group("DFG / process_map parameters (--mode dfg)")
    dfg.add_argument(
        "--min-activity-pct", type=float, default=0.01, metavar="FLOAT",
        help="Drop activities whose count < X * max_activity_count. Default: 0.01",
    )
    dfg.add_argument(
        "--top-n-edges", type=int, default=5, metavar="N",
        help="Per source node: keep only the top N outgoing edges. Default: 5",
    )
    dfg.add_argument(
        "--min-edge-pct", type=float, default=0.10, metavar="FLOAT",
        help="Drop edges whose count < X * dominant_outgoing_edge_from_that_source. Default: 0.10",
    )
    dfg.add_argument(
        "--min-edge-count", type=int, default=0, metavar="N",
        help="Absolute minimum edge count (before relative threshold). Default: 0 (auto = 1%% of cases)",
    )

    # ── Heuristics net parameters ─────────────────────────────────────────────
    heu = parser.add_argument_group("Heuristics net parameters (--mode heuristics)")
    heu.add_argument(
        "--dependency-threshold", type=float, default=0.5, metavar="FLOAT",
        help="Main noise knob: higher = fewer arcs (range 0–1). Default: 0.5",
    )
    heu.add_argument(
        "--and-threshold", type=float, default=0.65, metavar="FLOAT",
        help="AND-split/join detection threshold. Default: 0.65",
    )
    heu.add_argument(
        "--min-act-count", type=int, default=1, metavar="N",
        help="Minimum number of occurrences for an activity to be included. Default: 1",
    )
    heu.add_argument(
        "--min-dfg-occurrences", type=int, default=1, metavar="N",
        help="Minimum DFG edge occurrences to be considered. Default: 1",
    )
    heu.add_argument(
        "--loop-two-thresh", type=float, default=0.5, metavar="FLOAT",
        help="Length-2 loop detection threshold. Default: 0.5",
    )

    args = parser.parse_args()

    # Load event log
    if not os.path.exists(args.log):
        print(f"ERROR: event log not found at '{args.log}'")
        print("Run build_eventlog.py first to generate the parquet cache.")
        sys.exit(1)

    print(f"Loading event log: {args.log}")
    log_df = pd.read_csv(args.log)
    log_df["time:timestamp"] = pd.to_datetime(log_df["time:timestamp"], utc=True)

    # ── Activity filtering ─────────────────────────────────────────────────────
    if args.keep_activities:
        keep_set = {a.strip() for a in args.keep_activities.split(",")}
        before = log_df["concept:name"].nunique()
        log_df = log_df[log_df["concept:name"].isin(keep_set)]
        print(f"  --keep-activities: {before} → {log_df['concept:name'].nunique()} activities")
    elif args.exclude_activities:
        drop_set = {a.strip() for a in args.exclude_activities.split(",")}
        before = log_df["concept:name"].nunique()
        log_df = log_df[~log_df["concept:name"].isin(drop_set)]
        print(f"  --exclude-activities: {before} → {log_df['concept:name'].nunique()} activities")

    # ── Activity rename ────────────────────────────────────────────────────────
    if args.rename_activities:
        rename_map = {}
        for pair in args.rename_activities.split(","):
            parts = pair.split(":", 1)
            if len(parts) == 2:
                rename_map[parts[0].strip()] = parts[1].strip()
        if rename_map:
            log_df = log_df.copy()
            log_df["concept:name"] = log_df["concept:name"].replace(rename_map)
            print(f"  --rename-activities: {rename_map}")

    print(f"  {len(log_df):,} events  |  {log_df['case:concept:name'].nunique():,} cases  |  "
          f"{log_df['concept:name'].nunique()} activities\n")

    # Resolve output dir
    log_dir = os.path.dirname(os.path.abspath(args.log))
    slug = _slug(args, args.mode)
    out_dir = args.output or os.path.join(log_dir, "tune", slug)
    os.makedirs(out_dir, exist_ok=True)

    print(f"Mode   : {args.mode}")
    print(f"Output : {out_dir}\n")

    if args.mode == "dfg":
        print(f"Parameters:")
        print(f"  min_activity_pct  = {args.min_activity_pct}")
        print(f"  top_n_edges       = {args.top_n_edges}")
        print(f"  min_edge_pct      = {args.min_edge_pct}")
        print(f"  min_edge_count    = {args.min_edge_count}  (0 = auto: 1% of cases)")
        print(f"  pct_view          = {args.pct_view}")
        _run_dfg(log_df, out_dir, args)
    else:
        print(f"Parameters:")
        print(f"  dependency_threshold   = {args.dependency_threshold}")
        print(f"  and_threshold          = {args.and_threshold}")
        print(f"  min_act_count          = {args.min_act_count}")
        print(f"  min_dfg_occurrences    = {args.min_dfg_occurrences}")
        print(f"  loop_two_thresh        = {args.loop_two_thresh}")
        _run_heuristics(log_df, out_dir, args)

    if args.variants:
        _run_variants(log_df, out_dir, top_n=args.top_variants)


if __name__ == "__main__":
    main()
