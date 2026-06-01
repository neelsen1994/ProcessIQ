"""
Comparison: handcrafted pm_ar_invoice  vs  auto-detected invoice perspective.

Both use rnummer as the case ID. The handcrafted version uses domain-specific
SQL on t_rechnung only; the auto-detected version pulls from t_dokumente,
t_rechvorgang, t_verbvorgang — tables that share the rnummer column but don't
represent the invoice lifecycle in a semantically meaningful way.

Run from server_fastapi/:
    python compare_perspectives.py
"""
from __future__ import annotations

import sys
import os

# Make app.* importable without installing the package
sys.path.insert(0, os.path.dirname(__file__))

import pandas as pd
import pm4py
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.discovery.dfg import algorithm as dfg_discovery
from pm4py.algo.filtering.log.variants import variants_filter

from app.pm.perspective_eventlog import build_event_log as build_auto
from app.pm.pm_handcrafted import build_event_log as build_handcrafted

HANDCRAFTED_ID = "pm_ar_invoice"
AUTO_ID        = "invoice"


# ── helpers ───────────────────────────────────────────────────────────────────

def to_pm4py_log(df: pd.DataFrame):
    df = df.copy()
    df = df.dropna(subset=["timestamp"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df.dropna(subset=["timestamp"])
    df = pm4py.format_dataframe(
        df,
        case_id="project_id",
        activity_key="activity",
        timestamp_key="timestamp",
    )
    return log_converter.apply(df)


def basic_stats(df: pd.DataFrame, label: str) -> dict:
    cases = df["project_id"].nunique()
    events = len(df)
    activities = df["activity"].nunique()
    epc = df.groupby("project_id").size()
    return {
        "label":             label,
        "cases":             cases,
        "events":            events,
        "activities":        activities,
        "events/case mean":  round(epc.mean(), 2),
        "events/case median":round(epc.median(), 2),
        "events/case max":   int(epc.max()),
        "events/case min":   int(epc.min()),
    }


def case_duration_stats(df: pd.DataFrame) -> dict:
    df = df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts"])
    spans = df.groupby("project_id")["ts"].agg(["min", "max"])
    spans["duration_days"] = (spans["max"] - spans["min"]).dt.total_seconds() / 86400
    d = spans["duration_days"]
    return {
        "duration mean (days)":   round(d.mean(), 1),
        "duration median (days)": round(d.median(), 1),
        "duration max (days)":    round(d.max(), 1),
        "duration min (days)":    round(d.min(), 1),
        "zero-duration cases":    int((d == 0).sum()),
    }


def variant_stats(log) -> dict:
    variants = variants_filter.get_variants(log)
    total_cases = sum(len(v) for v in variants.values())
    top5 = sorted(variants.items(), key=lambda x: len(x[1]), reverse=True)[:5]
    return {
        "distinct variants":  len(variants),
        "top-1 variant %":    round(len(top5[0][1]) / total_cases * 100, 1) if top5 else 0,
        "top-5 cover %":      round(sum(len(v[1]) for v in top5) / total_cases * 100, 1) if top5 else 0,
        "top-1 trace":        " → ".join(top5[0][0]) if top5 else "",
    }


def dfg_complexity(log) -> dict:
    result = dfg_discovery.apply(log)
    # pm4py >= 2.3 returns just the dict; older versions return (dfg, sa, ea)
    dfg = result[0] if isinstance(result, tuple) else result
    return {
        "DFG nodes":  len(set(a for a, b in dfg) | set(b for a, b in dfg)),
        "DFG edges":  len(dfg),
    }


def activity_label_audit(df: pd.DataFrame) -> list[str]:
    """Return a list of activities sorted by frequency."""
    return (
        df["activity"]
        .value_counts()
        .reset_index()
        .rename(columns={"activity": "activity", "count": "count"})
        .apply(lambda r: f"  {r['activity']:40s}  {r['count']:>6d}", axis=1)
        .tolist()
    )


# ── main ──────────────────────────────────────────────────────────────────────

def run():
    print("=" * 70)
    print("BUILDING EVENT LOGS")
    print("=" * 70)

    print(f"\n[1/2] Handcrafted: {HANDCRAFTED_ID}")
    df_hc = build_handcrafted(HANDCRAFTED_ID)
    print(f"      → {len(df_hc)} events, {df_hc['project_id'].nunique()} cases")

    print(f"\n[2/2] Auto-detected: {AUTO_ID}")
    df_au = build_auto(AUTO_ID)
    print(f"      → {len(df_au)} events, {df_au['project_id'].nunique()} cases")

    print("\n" + "=" * 70)
    print("BASIC STATISTICS")
    print("=" * 70)

    stats_hc = basic_stats(df_hc, HANDCRAFTED_ID)
    stats_au = basic_stats(df_au, AUTO_ID)

    keys = [k for k in stats_hc if k != "label"]
    col_w = 32
    print(f"\n{'Metric':<{col_w}}  {'Handcrafted':>18}  {'Auto-detected':>18}")
    print("-" * (col_w + 42))
    for k in keys:
        print(f"{k:<{col_w}}  {str(stats_hc[k]):>18}  {str(stats_au[k]):>18}")

    print("\n" + "=" * 70)
    print("CASE DURATION (calendar days first → last event per case)")
    print("=" * 70)
    dur_hc = case_duration_stats(df_hc)
    dur_au = case_duration_stats(df_au)
    print(f"\n{'Metric':<{col_w}}  {'Handcrafted':>18}  {'Auto-detected':>18}")
    print("-" * (col_w + 42))
    for k in dur_hc:
        print(f"{k:<{col_w}}  {str(dur_hc[k]):>18}  {str(dur_au[k]):>18}")

    print("\n" + "=" * 70)
    print("PROCESS VARIANT ANALYSIS")
    print("=" * 70)
    log_hc = to_pm4py_log(df_hc)
    log_au = to_pm4py_log(df_au)
    var_hc = variant_stats(log_hc)
    var_au = variant_stats(log_au)
    print(f"\n{'Metric':<{col_w}}  {'Handcrafted':>18}  {'Auto-detected':>18}")
    print("-" * (col_w + 42))
    for k in var_hc:
        if k != "top-1 trace":
            print(f"{k:<{col_w}}  {str(var_hc[k]):>18}  {str(var_au[k]):>18}")

    print("\n  Handcrafted top-1 trace:")
    print(f"    {var_hc['top-1 trace']}")
    print("\n  Auto-detected top-1 trace:")
    print(f"    {var_au['top-1 trace']}")

    print("\n" + "=" * 70)
    print("DFG COMPLEXITY")
    print("=" * 70)
    dfg_hc = dfg_complexity(log_hc)
    dfg_au = dfg_complexity(log_au)
    print(f"\n{'Metric':<{col_w}}  {'Handcrafted':>18}  {'Auto-detected':>18}")
    print("-" * (col_w + 42))
    for k in dfg_hc:
        print(f"{k:<{col_w}}  {str(dfg_hc[k]):>18}  {str(dfg_au[k]):>18}")

    print("\n" + "=" * 70)
    print("ACTIVITY LABELS — Handcrafted")
    print("=" * 70)
    for line in activity_label_audit(df_hc):
        print(line)

    print("\n" + "=" * 70)
    print("ACTIVITY LABELS — Auto-detected")
    print("=" * 70)
    for line in activity_label_audit(df_au):
        print(line)

    print("\n" + "=" * 70)
    print("NOISE ANALYSIS: events with zero case duration in auto-detected")
    print("(same timestamp for all events in a case = likely cross-table artifact)")
    print("=" * 70)
    df_au2 = df_au.copy()
    df_au2["ts"] = pd.to_datetime(df_au2["timestamp"], utc=True, errors="coerce")
    spans_au = df_au2.groupby("project_id")["ts"].agg(["min", "max"])
    zero_dur = spans_au[spans_au["min"] == spans_au["max"]]
    pct_zero = round(len(zero_dur) / len(spans_au) * 100, 1) if len(spans_au) else 0
    print(f"\n  Zero-duration cases (auto): {len(zero_dur)} / {len(spans_au)} ({pct_zero}%)")

    # Show a sample of zero-duration cases to illustrate the artifact
    if not zero_dur.empty:
        sample_ids = zero_dur.index[:3].tolist()
        print("\n  Sample zero-duration case traces (auto-detected):")
        for cid in sample_ids:
            trace = df_au2[df_au2["project_id"] == str(cid)][["activity", "ts"]].sort_values("ts")
            print(f"\n    Case {cid}:")
            for _, row in trace.iterrows():
                print(f"      {str(row['ts'])[:19]}  {row['activity']}")

    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"""
  Handcrafted  ({HANDCRAFTED_ID}):
    - {stats_hc['cases']} cases, {stats_hc['activities']} activities, {var_hc['distinct variants']} variants
    - Domain-specific activities that reflect the invoice lifecycle
    - Business-meaningful traces (create → book → due → paid)

  Auto-detected ({AUTO_ID}):
    - {stats_au['cases']} cases, {stats_au['activities']} activities, {var_au['distinct variants']} variants
    - Generic labels from timestamp column names (e.g. 'Modiat', 'Recorded')
    - Pulls events from t_dokumente / t_rechvorgang / t_verbvorgang
      which link to rnummer but don't represent the invoice lifecycle
    - {pct_zero}% zero-duration cases (cross-table noise)
""")


if __name__ == "__main__":
    run()
