"""Artifact persistence — saves/loads preprocessing outputs under artifacts/{run_id}/."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_ARTIFACTS_DIR = os.getenv("ARTIFACTS_DIR", "./artifacts")


def _run_dir(run_id: str) -> Path:
    d = Path(_ARTIFACTS_DIR) / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def save_artifact(run_id: str, filename: str, data: Any) -> str:
    path = _run_dir(run_id) / filename
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
    return str(path)


def load_artifact(run_id: str, filename: str) -> Any:
    path = _run_dir(run_id) / filename
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_runs() -> List[Dict[str, Any]]:
    base = Path(_ARTIFACTS_DIR)
    if not base.exists():
        return []
    runs = []
    for d in sorted(base.iterdir()):
        if d.is_dir():
            files = [f.name for f in d.iterdir() if f.is_file()]
            runs.append({"run_id": d.name, "files": files, "path": str(d)})
    return runs


def latest_artifact(filename: str) -> Optional[Any]:
    """Load the file from the most recent run that has it."""
    base = Path(_ARTIFACTS_DIR)
    if not base.exists():
        return None
    for d in sorted(base.iterdir(), reverse=True):
        candidate = d / filename
        if candidate.exists():
            with open(candidate, "r", encoding="utf-8") as f:
                return json.load(f)
    return None
