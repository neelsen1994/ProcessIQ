"""
Build pm4py-ready event logs from onboarding `perspectives.json` artifacts.

A perspective describes, for a chosen case-id column, which tables are
activity tables and which timestamp columns in them represent events.
This module turns that spec into a unified DataFrame with columns
``project_id``, ``activity``, ``timestamp`` — the same shape the legacy
legacy Client C MySQL pipeline produced, so downstream pm4py code is reusable.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from app.db import artifacts as _artifacts
from app.db.connection import get_connection

logger = logging.getLogger(__name__)

_PERSPECTIVES_FILE = "perspectives.json"

# Perspectives excluded from the frontend dropdown.
# The builders and registries are untouched — data is still accessible via API,
# but these IDs are stripped from the listing endpoint so they don't appear in the UI.
_HIDDEN_PERSPECTIVES: frozenset = frozenset({
    "pm_workforce",       # Client A workforce time-tracking
    "pm_client_b_workforce",    # Client B workforce time-tracking
    "pm_procurement",     # Client A procurement / goods receipt
})


# ─── Artifact access ─────────────────────────────────────────────────────────

def _load_latest_perspectives() -> List[Dict[str, Any]]:
    """Back-compat helper: latest perspectives.json across all partners."""
    data = _artifacts.latest_artifact(_PERSPECTIVES_FILE)
    if not data:
        return []
    return data if isinstance(data, list) else []


_CASE_ID_LABEL_CACHE: Optional[Dict[str, str]] = None
_HANDCRAFTED_LABEL_CACHE: Optional[Dict[str, str]] = None


def _handcrafted_case_id_labels() -> Dict[str, str]:
    """Merged perspective_id → friendly case-id label from both handcrafted
    registries. Client A labels can't come from the on-disk artifact (a snapshot
    written before the field existed), so we look them up from the code."""
    global _CASE_ID_LABEL_CACHE
    if _CASE_ID_LABEL_CACHE is None:
        labels: Dict[str, str] = {}
        for mod_name in ("pm_handcrafted", "pm_handcrafted_client_b", "pm_handcrafted_client_c"):
            try:
                mod = __import__(f"app.pm.{mod_name}", fromlist=["_CASE_ID_LABELS"])
                labels.update(getattr(mod, "_CASE_ID_LABELS", {}) or {})
            except Exception:  # noqa: BLE001
                pass
        _CASE_ID_LABEL_CACHE = labels
    return _CASE_ID_LABEL_CACHE


def _handcrafted_labels() -> Dict[str, str]:
    """Merged perspective_id → display label from both handcrafted registries.

    The artifact file can contain stale English labels written before the
    German translations were added.  Code-defined labels always take precedence.
    """
    global _HANDCRAFTED_LABEL_CACHE
    if _HANDCRAFTED_LABEL_CACHE is None:
        labels: Dict[str, str] = {}
        for mod_name in ("pm_handcrafted", "pm_handcrafted_client_b", "pm_handcrafted_client_c"):
            try:
                mod = __import__(f"app.pm.{mod_name}", fromlist=["_REGISTRY"])
                for pid, cfg in (getattr(mod, "_REGISTRY", {}) or {}).items():
                    lbl = cfg.get("label")
                    if lbl:
                        labels[pid] = lbl
            except Exception:  # noqa: BLE001
                pass
        _HANDCRAFTED_LABEL_CACHE = labels
    return _HANDCRAFTED_LABEL_CACHE


def _summarize(p: Dict[str, Any], partner: Optional[str]) -> Dict[str, Any]:
    pid = p.get("perspective_id")
    # Friendly case-id name: artifact value → code registry → raw column name.
    case_id_label = (
        p.get("case_id_label")
        or _handcrafted_case_id_labels().get(pid)
        or p.get("case_id_column")
    )
    # Display label: code registry wins over artifact to guard against stale
    # English labels written before German translations were added.
    label = _handcrafted_labels().get(pid) or p.get("label")
    return {
        "perspective_id": pid,
        "label": label,
        "case_id_column": p.get("case_id_column"),
        "case_id_label": case_id_label,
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

    Handcrafted Client B perspectives live in ``pm_handcrafted_client_b``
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
            if pid in seen_ids or pid in _HIDDEN_PERSPECTIVES:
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
            if pid in seen_ids or pid in _HIDDEN_PERSPECTIVES:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, flat_partner))

    # Merge in the code-defined Client B handcrafted perspectives. Their
    # artifact file (auto-detected, 184 noisy fk_* entries) doesn't contain
    # them, so the registry is the only source of truth.
    try:
        from app.pm import pm_handcrafted_client_b as _gb
        for p in _gb.as_perspective_json(partner="client_b"):
            pid = p.get("perspective_id")
            if pid in seen_ids or pid in _HIDDEN_PERSPECTIVES:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, "client_b"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping Client B handcrafted merge: %s", exc)

    # Merge in the Client C handcrafted perspectives (MySQL / procmine).
    try:
        from app.pm import pm_handcrafted_client_c as _bn
        for p in _bn.as_perspective_json(partner="client_c"):
            pid = p.get("perspective_id")
            if pid in seen_ids or pid in _HIDDEN_PERSPECTIVES:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, "client_c"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping Client C handcrafted merge: %s", exc)

    # Merge in Client A code-defined perspectives not yet written to perspectives.json
    # (e.g. pm_project_execution added after the initial onboarding run).
    try:
        from app.pm import pm_handcrafted as _ks
        for p in _ks.as_perspective_json():
            pid = p.get("perspective_id")
            if pid in seen_ids or pid in _HIDDEN_PERSPECTIVES:
                continue
            seen_ids.add(pid)
            out.append(_summarize(p, "client_a"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping Client A handcrafted merge: %s", exc)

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
