"""Artifact persistence — partner-scoped layout.

Layout: ``artifacts/<partner_slug>/<run_id>/<file>``.

Writes go under the partner subfolder (defaulting to ``ARTIFACTS_PARTNER`` env
var, which is "konz and schaefer" today). Reads fall back to the legacy flat
layout ``artifacts/<run_id>/<file>`` so older runs created before this change
keep loading.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

_ARTIFACTS_DIR = os.getenv("ARTIFACTS_DIR", "./artifacts")
_DEFAULT_PARTNER = os.getenv("ARTIFACTS_PARTNER", "konz and schaefer")

# Run-id stamps look like ``20260415T083934Z``; anything else at the artifact
# root is treated as a partner directory.
_RUN_RE = re.compile(r"^\d{8}T\d{6}Z$")

# Canonical short slugs for known partners — keeps directory names tidy.
_PARTNER_SLUG_OVERRIDES = {
    "konz and schaefer": "konzschaefer",
    "konz & schaefer": "konzschaefer",
    "konz-schaefer": "konzschaefer",
    "konzschaefer": "konzschaefer",
    "bohnert": "bohnert",
    "gottsberg": "gottsberg",
    "kotyza": "kotyza",
}

# Reverse map (slug → display name) so consumers can recover the partner
# label from a folder name.
_SLUG_TO_PARTNER = {
    "konzschaefer": "konz and schaefer",
    "bohnert": "bohnert",
    "gottsberg": "gottsberg",
    "kotyza": "kotyza",
}


def partner_slug(partner: Optional[str]) -> Optional[str]:
    """Normalize a partner name to a filesystem-safe slug. ``None`` → ``None``."""
    if not partner:
        return None
    s = partner.strip().lower()
    if s in _PARTNER_SLUG_OVERRIDES:
        return _PARTNER_SLUG_OVERRIDES[s]
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or None


def partner_from_slug(slug: Optional[str]) -> Optional[str]:
    """Reverse the slug → display name mapping."""
    if not slug:
        return None
    return _SLUG_TO_PARTNER.get(slug, slug)


def _run_dir(run_id: str, partner: Optional[str] = None) -> Path:
    slug = partner_slug(partner)
    base = Path(_ARTIFACTS_DIR)
    d = (base / slug / run_id) if slug else (base / run_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _resolve_run_dir(run_id: str, partner: Optional[str] = None) -> Optional[Path]:
    """Find the on-disk dir for ``(run_id, partner)``.

    With ``partner=None`` we search every partner subdir and the legacy flat
    layout, returning the first match.
    """
    base = Path(_ARTIFACTS_DIR)
    if not base.exists():
        return None
    slug = partner_slug(partner)
    if slug:
        d = base / slug / run_id
        return d if d.is_dir() else None
    # Search across partner subdirs first, then flat layout.
    for child in base.iterdir():
        if not child.is_dir():
            continue
        if _RUN_RE.match(child.name):
            if child.name == run_id:
                return child
            continue
        candidate = child / run_id
        if candidate.is_dir():
            return candidate
    return None


def _iter_run_dirs(
    partner: Optional[str] = None,
) -> Iterator[Tuple[str, Optional[str], Path]]:
    """Yield ``(run_id, partner_slug_or_None, dir_path)`` for matching runs."""
    base = Path(_ARTIFACTS_DIR)
    if not base.exists():
        return
    target_slug = partner_slug(partner)
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        if _RUN_RE.match(child.name):
            # Legacy flat run dir.
            if target_slug:
                continue
            yield child.name, None, child
        else:
            # Partner directory.
            if target_slug and target_slug != child.name:
                continue
            for run_dir in sorted(child.iterdir()):
                if run_dir.is_dir() and _RUN_RE.match(run_dir.name):
                    yield run_dir.name, child.name, run_dir


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def save_artifact(
    run_id: str,
    filename: str,
    data: Any,
    partner: Optional[str] = None,
) -> str:
    target_partner = partner if partner is not None else _DEFAULT_PARTNER
    path = _run_dir(run_id, target_partner) / filename
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
    return str(path)


def load_artifact(
    run_id: str,
    filename: str,
    partner: Optional[str] = None,
) -> Any:
    d = _resolve_run_dir(run_id, partner)
    if d is None:
        raise FileNotFoundError(
            f"Run {run_id!r} not found under artifacts dir {_ARTIFACTS_DIR!r}"
            + (f" for partner {partner!r}" if partner else "")
        )
    path = d / filename
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_runs(partner: Optional[str] = None) -> List[Dict[str, Any]]:
    runs: List[Dict[str, Any]] = []
    for run_id, slug, d in _iter_run_dirs(partner):
        files = [f.name for f in d.iterdir() if f.is_file()]
        runs.append({
            "run_id": run_id,
            "partner": slug,
            "files": files,
            "path": str(d),
        })
    return runs


def latest_artifact(
    filename: str,
    partner: Optional[str] = None,
) -> Optional[Any]:
    """Load ``filename`` from the most recent run that contains it.

    Run IDs are UTC stamps that sort lexically, so the largest run_id is the
    newest. With ``partner=None`` we look across every partner folder plus the
    legacy flat layout; otherwise we restrict to the named partner.
    """
    candidates: List[Tuple[str, Path]] = []
    for run_id, _slug, d in _iter_run_dirs(partner):
        candidate = d / filename
        if candidate.exists():
            candidates.append((run_id, candidate))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    with open(candidates[0][1], "r", encoding="utf-8") as f:
        return json.load(f)
