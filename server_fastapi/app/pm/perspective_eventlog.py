"""
Build pm4py-ready event logs from onboarding `perspectives.json` artifacts.

A perspective describes, for a chosen case-id column, which tables are
activity tables and which timestamp columns in them represent events.
This module turns that spec into a unified DataFrame with columns
``project_id``, ``activity``, ``timestamp`` — the same shape the legacy
legacy Bohnert MySQL pipeline produced, so downstream pm4py code is reusable.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from app.db import artifacts as _artifacts
from app.db.connection import get_connection

logger = logging.getLogger(__name__)

_PERSPECTIVES_FILE = "perspectives.json"


# ─── Artifact access ─────────────────────────────────────────────────────────

def _load_latest_perspectives() -> List[Dict[str, Any]]:
    """Back-compat helper: latest perspectives.json across all partners."""
    data = _artifacts.latest_artifact(_PERSPECTIVES_FILE)
    if not data:
        return []
    return data if isinstance(data, list) else []


def _summarize(p: Dict[str, Any], partner: Optional[str]) -> Dict[str, Any]:
    return {
        "perspective_id": p.get("perspective_id"),
        "label": p.get("label"),
        "case_id_column": p.get("case_id_column"),
        "anchor_table": p.get("anchor_table"),
        "activity_table_count": p.get("activity_table_count"),
        "coverage": p.get("coverage"),
        "confidence": p.get("confidence"),
        "detection_method": p.get("_detection_method"),
        "software_partner": partner,
    }


def list_perspectives_summary() -> List[Dict[str, Any]]:
    """Lightweight list for the frontend dropdown.

    Iterates over every partner folder in the artifacts dir and returns the
    union of their latest ``perspectives.json`` entries, tagged with the
    partner the artifact lives under.

    Handcrafted Gottsberg perspectives live in ``pm_handcrafted_gottsberg``
    rather than an artifact file, so we merge them in explicitly here.
    """
    out: List[Dict[str, Any]] = []
    seen_ids: set = set()

    # Partner-scoped folders.
    seen_partners: set = set()
    for _run_id, slug, _path in _artifacts._iter_run_dirs(partner=None):
        if slug is None or slug in seen_partners:
            continue
        seen_partners.add(slug)
        data = _artifacts.latest_artifact(_PERSPECTIVES_FILE, partner=slug)
        if not isinstance(data, list):
            continue
        partner_name = _artifacts.partner_from_slug(slug)
        for p in data:
            pid = p.get("perspective_id")
            if pid in seen_ids:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, partner_name))

    # Legacy flat layout — fall back to a default partner when present.
    flat_data = _load_latest_perspectives()
    if flat_data:
        flat_partner = _artifacts.partner_from_slug(
            _artifacts.partner_slug(_artifacts._DEFAULT_PARTNER)
        )
        for p in flat_data:
            pid = p.get("perspective_id")
            if pid in seen_ids:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, flat_partner))

    # Merge in the code-defined Gottsberg handcrafted perspectives. Their
    # artifact file (auto-detected, 184 noisy fk_* entries) doesn't contain
    # them, so the registry is the only source of truth.
    try:
        from app.pm import pm_handcrafted_gottsberg as _gb
        for p in _gb.as_perspective_json(partner="gottsberg"):
            pid = p.get("perspective_id")
            if pid in seen_ids:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, "gottsberg"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping Gottsberg handcrafted merge: %s", exc)

    return out


def _find_perspective(perspective_id: str) -> Optional[Dict[str, Any]]:
    """Find a perspective by id by scanning every partner's latest artifact."""
    seen_partners: set = set()
    for _run_id, slug, _path in _artifacts._iter_run_dirs(partner=None):
        if slug is None or slug in seen_partners:
            continue
        seen_partners.add(slug)
        data = _artifacts.latest_artifact(_PERSPECTIVES_FILE, partner=slug)
        if not isinstance(data, list):
            continue
        for p in data:
            if p.get("perspective_id") == perspective_id:
                return p
    # Legacy flat layout fallback.
    for p in _load_latest_perspectives():
        if p.get("perspective_id") == perspective_id:
            return p
    return None


# ─── Event-log assembly ──────────────────────────────────────────────────────

def _split_qualified(full_table: str) -> Tuple[str, str]:
    if "." in full_table:
        schema, table = full_table.split(".", 1)
    else:
        schema, table = "public", full_table
    return schema, table


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _fetch_activity_events(
    conn,
    full_table: str,
    case_col: str,
    ts_col: str,
    activity: str,
) -> pd.DataFrame:
    schema, table = _split_qualified(full_table)
    sql = (
        f"SELECT {_quote_ident(case_col)} AS project_id, "
        f"{_quote_ident(ts_col)} AS ts "
        f"FROM {_quote_ident(schema)}.{_quote_ident(table)} "
        f"WHERE {_quote_ident(case_col)} IS NOT NULL "
        f"AND {_quote_ident(ts_col)} IS NOT NULL"
    )
    df = pd.read_sql(sql, conn)
    if df.empty:
        return df
    df["activity"] = activity
    return df


def build_event_log(perspective_id: str) -> pd.DataFrame:
    """
    Build an event log DataFrame (columns: project_id, activity, timestamp)
    for the given perspective, sourced from PostgreSQL via
    ``app.db.connection.get_connection``.

    Handcrafted pm_ perspectives (pm_ar_invoice, pm_project_delivery, …) are
    dispatched to their purpose-built SQL builders in pm_handcrafted.py instead
    of going through the generic activity_tables spec.
    """
    from app.pm import pm_handcrafted  # local import — avoids circular at module load
    if pm_handcrafted.is_handcrafted(perspective_id):
        return pm_handcrafted.build_event_log(perspective_id)

    perspective = _find_perspective(perspective_id)
    if perspective is None:
        raise ValueError(
            f"Perspective '{perspective_id}' not found in latest perspectives artifact"
        )

    frames: List[pd.DataFrame] = []
    conn = get_connection()
    try:
        for at in perspective.get("activity_tables", []):
            table = at["table"]
            case_col = at["case_id_column"]
            for ev in at.get("events", []):
                ts_col = ev.get("timestamp_column")
                activity = ev.get("activity")
                if not ts_col or not activity:
                    continue
                try:
                    df = _fetch_activity_events(conn, table, case_col, ts_col, activity)
                except Exception as exc:
                    logger.warning(
                        "Skipping %s.%s (%s → %s): %s",
                        table, ts_col, case_col, activity, exc,
                    )
                    continue
                if not df.empty:
                    frames.append(df)
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if not frames:
        return pd.DataFrame(columns=["project_id", "activity", "timestamp"])

    event_log = pd.concat(frames, ignore_index=True)

    ts = pd.to_datetime(event_log["ts"], errors="coerce", utc=True)
    event_log = event_log.loc[ts.notna()].copy()
    ts = ts.loc[event_log.index]
    event_log["timestamp"] = ts.dt.strftime("%Y-%m-%d %H:%M:%S") + "+0000"
    event_log = event_log.drop(columns=["ts"])

    event_log["project_id"] = event_log["project_id"].astype(str)

    logger.info(
        "Built event log for perspective '%s': %d events across %d activities",
        perspective_id, len(event_log), event_log["activity"].nunique(),
    )
    return event_log.reset_index(drop=True)
