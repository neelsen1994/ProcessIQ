"""
Report bundle — single builder that stitches every metric family into one
nested dict. Persisted per (run, perspective) as
``artifacts/<run>/report_<perspective>.json`` so the /pm-report/ endpoint
can skip recomputation when nothing changed.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from app.db import artifacts as _artifacts

from . import bi_metrics, bottlenecks, data_quality, heunet_metrics, process_metrics

logger = logging.getLogger(__name__)


def _find_perspective(perspective_id: str) -> Optional[Dict[str, Any]]:
    """Locate the perspective metadata across every partner artifact and the
    code-defined handcrafted registries. The legacy flat-artifact lookup
    misses Client B's handcrafted perspectives because they live in
    ``pm_handcrafted_client_b`` rather than any on-disk perspectives.json.
    """
    # Partner-scoped artifacts (Client A, Client C, Client B auto-detected, …).
    seen_slugs: set = set()
    for _run, slug, _path in _artifacts._iter_run_dirs(partner=None):
        if slug is None or slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        for p in (_artifacts.latest_artifact("perspectives.json", partner=slug) or []):
            if p.get("perspective_id") == perspective_id:
                return p
    # Legacy flat layout.
    for p in (_artifacts.latest_artifact("perspectives.json") or []):
        if p.get("perspective_id") == perspective_id:
            return p
    # Code-defined Client B handcrafted registry (no artifact file backs them).
    try:
        from app.pm import pm_handcrafted_client_b as _gb
        for p in _gb.as_perspective_json(partner="client_b"):
            if p.get("perspective_id") == perspective_id:
                return p
    except Exception as exc:  # noqa: BLE001
        logger.debug("Client B handcrafted lookup failed: %s", exc)
    # Code-defined Client C handcrafted registry (MySQL / procmine).
    try:
        from app.pm import pm_handcrafted_client_c as _bn
        for p in _bn.as_perspective_json(partner="client_c"):
            if p.get("perspective_id") == perspective_id:
                return p
    except Exception as exc:  # noqa: BLE001
        logger.debug("Client C handcrafted lookup failed: %s", exc)
    # Code-defined Client A handcrafted registry (perspectives not yet in artifact).
    try:
        from app.pm import pm_handcrafted as _ks
        for p in _ks.as_perspective_json():
            if p.get("perspective_id") == perspective_id:
                return p
    except Exception as exc:  # noqa: BLE001
        logger.debug("Client A handcrafted lookup failed: %s", exc)
    return None


def build_report_bundle(
    perspective_id: str,
    log,
    heu_net=None,
    include_bi: bool = True,
    include_source_dq: bool = True,
) -> Dict[str, Any]:
    perspective = _find_perspective(perspective_id)

    cases = process_metrics.case_metrics(log)
    acts = process_metrics.activity_metrics(log)
    wt_df = process_metrics.waiting_time_df(log)
    wt_summary = process_metrics.waiting_time_summary(wt_df)
    variants = process_metrics.variant_metrics(log)
    throughput = process_metrics.throughput_by_period(log, period="M")

    bn = bottlenecks.find_bottlenecks(wt_df, mode="dynamic", std_factor=1.5)

    connections: Dict[str, Any] = {"strong": [], "medium": [], "weak": []}
    loops: list = []
    if heu_net is not None:
        try:
            connections = heunet_metrics.analyze_connections(heu_net)
        except Exception as exc:
            logger.warning("analyze_connections failed: %s", exc)
        try:
            loops = heunet_metrics.find_loops(heu_net)
        except Exception as exc:
            logger.warning("find_loops failed: %s", exc)

    dq_log = data_quality.log_dq(log)
    dq_sources = data_quality.source_table_dq(perspective) if include_source_dq else []

    bi: Dict[str, Any] = {}
    if include_bi:
        try:
            allow = None
            if perspective:
                allow = [at["table"] for at in perspective.get("activity_tables", [])]
            bi = bi_metrics.compute_bi_metrics(table_allowlist=allow)
        except Exception as exc:
            logger.warning("BI metrics failed: %s", exc)
            bi = {"error": str(exc)}

    bundle = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "perspective": {
            "perspective_id": perspective_id,
            "label": perspective.get("label") if perspective else None,
            "case_id_column": perspective.get("case_id_column") if perspective else None,
            "activity_table_count": perspective.get("activity_table_count") if perspective else None,
        },
        "overview": {
            "total_cases": cases["total_cases"],
            "total_events": sum(acts["activity_frequencies"].values()),
            "n_activities": acts["n_activities"],
            "n_variants": variants["distinct_variants"],
        },
        "case_kpis": cases,
        "activity_kpis": {
            **acts,
            "waiting_time_summary": wt_summary,
        },
        "throughput_monthly": throughput,
        "variants": variants,
        "bottlenecks": bn,
        "connections": connections,
        "loops": loops,
        "data_quality": {
            "log": dq_log,
            "sources": dq_sources,
        },
        "bi": bi,
    }
    return bundle


def persist_report(run_id: str, perspective_id: str, bundle: Dict[str, Any]) -> Path:
    filename = f"report_{perspective_id}.json"
    path = _artifacts.save_artifact(run_id, filename, bundle)
    return Path(path)


def load_persisted_report(run_id: str, perspective_id: str) -> Optional[Dict[str, Any]]:
    try:
        return _artifacts.load_artifact(run_id, f"report_{perspective_id}.json")
    except FileNotFoundError:
        return None


def latest_report(perspective_id: str) -> Optional[Dict[str, Any]]:
    return _artifacts.latest_artifact(f"report_{perspective_id}.json")
