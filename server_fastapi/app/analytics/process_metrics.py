"""
Process-mining metrics — case, activity, waiting-time, variants.

Replaces the monolithic ``calculate_performance_metrics`` in main.py with
small, composable helpers that don't hardcode column names.
"""
from __future__ import annotations

import statistics
from collections import Counter
from typing import Any, Dict, List, Tuple

import pandas as pd
import pm4py as pm


# ─── Case-level ──────────────────────────────────────────────────────────────

def case_metrics(log) -> Dict[str, Any]:
    """Per-case duration summary (days)."""
    durations: List[float] = []
    for case in log:
        if len(case) < 2:
            continue
        delta = case[-1]["time:timestamp"] - case[0]["time:timestamp"]
        durations.append(delta.total_seconds() / 86400.0)

    if not durations:
        return {
            "total_cases": len(log),
            "avg_case_duration_days": 0.0,
            "median_case_duration_days": 0.0,
            "p95_case_duration_days": 0.0,
            "completed_cases": 0,
        }

    s = pd.Series(durations)
    return {
        "total_cases": len(log),
        "completed_cases": int((s > 0).sum()),
        "avg_case_duration_days": float(s.mean()),
        "median_case_duration_days": float(s.median()),
        "p95_case_duration_days": float(s.quantile(0.95)),
        "min_case_duration_days": float(s.min()),
        "max_case_duration_days": float(s.max()),
    }


# ─── Activity-level ──────────────────────────────────────────────────────────

def activity_metrics(log) -> Dict[str, Any]:
    freqs = pm.get_event_attribute_values(log, "concept:name")
    start_acts = pm.get_start_activities(log)
    end_acts = pm.get_end_activities(log)
    return {
        "activity_frequencies": dict(freqs),
        "start_activities": dict(start_acts),
        "end_activities": dict(end_acts),
        "n_activities": len(freqs),
    }


# ─── Waiting-time DataFrame ──────────────────────────────────────────────────

def waiting_time_df(log) -> pd.DataFrame:
    """
    Long-form DF: one row per (src → tgt) transition in every case.
    Columns: case_id, src, tgt, waiting_time_days.
    """
    rows: List[Dict[str, Any]] = []
    for case in log:
        case_id = case.attributes.get("concept:name") or (
            case[0]["project_id"] if len(case) and "project_id" in case[0] else None
        )
        for i in range(len(case) - 1):
            gap = (case[i + 1]["time:timestamp"] - case[i]["time:timestamp"]).total_seconds() / 86400.0
            rows.append({
                "case_id": case_id,
                "src": case[i]["concept:name"],
                "tgt": case[i + 1]["concept:name"],
                "waiting_time_days": gap,
            })
    return pd.DataFrame(rows, columns=["case_id", "src", "tgt", "waiting_time_days"])


def waiting_time_summary(df: pd.DataFrame) -> Dict[str, float]:
    if df.empty:
        return {}
    g = df.groupby("src")["waiting_time_days"].agg(["mean", "median", "max", "count"])
    return {
        act: {
            "mean_days": float(row["mean"]),
            "median_days": float(row["median"]),
            "max_days": float(row["max"]),
            "n_transitions": int(row["count"]),
        }
        for act, row in g.iterrows()
    }


# ─── Variants ────────────────────────────────────────────────────────────────

def variant_metrics(log, top_n: int = 10) -> Dict[str, Any]:
    """Distinct trace variants, top-N by frequency, rework rate."""
    variants: List[Tuple[str, ...]] = []
    rework_cases = 0
    for case in log:
        trace = tuple(ev["concept:name"] for ev in case)
        variants.append(trace)
        if len(trace) != len(set(trace)):
            rework_cases += 1

    counter = Counter(variants)
    top = [
        {"variant": list(v), "count": c, "length": len(v)}
        for v, c in counter.most_common(top_n)
    ]
    return {
        "distinct_variants": len(counter),
        "top_variants": top,
        "rework_cases": rework_cases,
        "rework_rate": (rework_cases / len(log)) if len(log) else 0.0,
    }


# ─── Throughput over time ────────────────────────────────────────────────────

def throughput_by_period(log, period: str = "M") -> Dict[str, int]:
    """Cases started per ISO period (default: month). Returns {period_str: count}."""
    starts = []
    for case in log:
        if len(case):
            starts.append(case[0]["time:timestamp"])
    if not starts:
        return {}
    s = pd.Series(pd.to_datetime(starts, utc=True))
    counts = s.dt.to_period(period).value_counts().sort_index()
    return {str(p): int(c) for p, c in counts.items()}
