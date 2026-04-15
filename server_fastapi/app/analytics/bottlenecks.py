"""
Bottleneck detection — single unified API.

Replaces the four ``find_bottlenecks*`` variants in main.py. Computes both
(a) per-activity aggregate bottlenecks and (b) per-case incidents, with
either static thresholds or dynamic mean+k·std per activity.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd


def find_bottlenecks(
    df: pd.DataFrame,
    mode: str = "dynamic",
    std_factor: float = 1.5,
    thresholds: Optional[Dict[str, float]] = None,
    global_threshold: float = 3.0,
    top_n_incidents: int = 50,
) -> Dict[str, Any]:
    """
    Args:
        df: output of process_metrics.waiting_time_df().
        mode: "dynamic" → per-activity threshold = mean + std_factor·std.
              "static"  → use ``thresholds[activity]`` with fallback.
        top_n_incidents: cap on per-case bottleneck list (sorted by waiting time).

    Returns:
        {
          "by_activity": [{activity, avg_waiting_days, threshold_days, frequency,
                           max_waiting_days, impact_factor}],
          "by_case":     [{case_id, activity, waiting_days, threshold_days, tgt,
                           impact_factor}],
          "thresholds":  {activity: threshold_days},
          "mode": mode,
        }
    """
    if df.empty:
        return {"by_activity": [], "by_case": [], "thresholds": {}, "mode": mode}

    # ── Thresholds per activity ──
    stats = df.groupby("src")["waiting_time_days"].agg(["mean", "std", "max", "count"]).fillna(0)

    thresholds_out: Dict[str, float] = {}
    if mode == "dynamic":
        for act, row in stats.iterrows():
            thresholds_out[act] = float(row["mean"] + std_factor * row["std"])
    else:
        for act in stats.index:
            thresholds_out[act] = float((thresholds or {}).get(act, global_threshold))

    # ── Aggregate (per-activity) ──
    by_activity: List[Dict[str, Any]] = []
    for act, row in stats.iterrows():
        th = thresholds_out[act]
        if row["mean"] >= th and row["count"] >= 2:
            by_activity.append({
                "activity": act,
                "avg_waiting_days": round(float(row["mean"]), 2),
                "threshold_days": round(th, 2),
                "frequency": int(row["count"]),
                "max_waiting_days": round(float(row["max"]), 2),
                "impact_factor": round(float(row["mean"] * row["count"]), 2),
            })
    by_activity.sort(key=lambda x: x["impact_factor"], reverse=True)

    # ── Incidents (per-case) ──
    incidents: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        th = thresholds_out.get(row["src"], global_threshold)
        if row["waiting_time_days"] >= th:
            incidents.append({
                "case_id": row["case_id"],
                "activity": row["src"],
                "tgt": row["tgt"],
                "waiting_days": round(float(row["waiting_time_days"]), 2),
                "threshold_days": round(th, 2),
                "impact_factor": round(float(row["waiting_time_days"]), 2),
            })
    incidents.sort(key=lambda x: x["waiting_days"], reverse=True)

    return {
        "by_activity": by_activity,
        "by_case": incidents[:top_n_incidents],
        "n_incidents": len(incidents),
        "thresholds": {k: round(v, 2) for k, v in thresholds_out.items()},
        "mode": mode,
    }
