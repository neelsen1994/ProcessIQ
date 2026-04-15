"""Analytics package — clean replacements for the legacy PM metric helpers in main.py.

Public surface:
    build_report_bundle(perspective_id, log, heu_net) -> dict
    persist_report(run_id, perspective_id, bundle) -> Path
"""
from .report_bundle import build_report_bundle, persist_report  # noqa: F401
