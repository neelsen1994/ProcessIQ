#!/usr/bin/env python3
"""
Project Cycle Process → PM4Py Heuristics Miner (PostgreSQL)

- Connects to Postgres (SQLAlchemy + psycopg driver)
- Extracts events from these tables (project id + timestamps):
    kd, textkopf, rgausgang, Mahnen, wartvert
- Builds a unified event log with preprocessing/validation
- Runs Heuristics Miner and saves the graph (PNG/SVG)

Usage:
  python project_cycle_heuristics_miner.py \
    --db-host 141.79.71.206 --db-port 5433 --db-name YOURDB \
    --db-user YOURUSER --db-pass YOURPASS \
    --out-dir ./out --format png

Tip: You can also set env vars:
  PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD
"""

from __future__ import annotations

import os
import argparse
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from pm4py.objects.log.util import dataframe_utils
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.discovery.heuristics import algorithm as heuristics_miner
from pm4py.visualization.heuristics_net import visualizer as hn_vis
from pm4py.algo.discovery.dfg import algorithm as dfg_discovery
from pm4py.visualization.dfg import visualizer as dfg_vis
from pm4py.algo.filtering.dfg import dfg_filtering

from pm4py.statistics.start_activities.log import get as start_activities_get
from pm4py.statistics.end_activities.log import get as end_activities_get
from pm4py.statistics.attributes.log import get as attr_get



# -----------------------------
# DB connection (best-practice-ish, simple)
# -----------------------------
def make_engine(
    host: str,
    port: int,
    dbname: str,
    user: str,
    password: str,
) -> Engine:
    # Prefer psycopg (psycopg3) driver if installed; fallback to psycopg2.
    # SQLAlchemy URL formats:
    #   postgresql+psycopg://
    #   postgresql+psycopg2://
    driver = "psycopg"
    try:
        import psycopg  # noqa: F401
    except Exception:
        driver = "psycopg2"

    url = f"postgresql+{driver}://{user}:{password}@{host}:{port}/{dbname}"
    # pool_pre_ping avoids stale connections
    engine = create_engine(url, pool_pre_ping=True, future=True)
    return engine


# -----------------------------
# Helpers: event building & validation
# -----------------------------
def _coerce_ts(series: pd.Series) -> pd.Series:
    # Robust timestamp parsing (handles invalid dates -> NaT)
    s = pd.to_datetime(series, errors="coerce", utc=False)
    # Drop timezone info if any (PM4Py typically expects naive timestamps)
    try:
        s = s.dt.tz_localize(None)
    except Exception:
        pass
    return s


def _clean_project_id(series: pd.Series) -> pd.Series:
    # Project IDs in your system look like strings (e.g., "KD2005", "99-00008", etc.)
    # Ensure string, strip, and convert empty -> NA
    s = series.astype("string").str.strip()
    s = s.replace({"": pd.NA, "None": pd.NA, "nan": pd.NA})
    return s


def add_events_from_timestamp(
    df_src: pd.DataFrame,
    project_col: str,
    ts_col: str,
    activity_name: str,
    table_name: str,
) -> pd.DataFrame:
    """
    Converts one (project_id, timestamp) column pair into event rows.
    """
    if df_src.empty or project_col not in df_src.columns or ts_col not in df_src.columns:
        return pd.DataFrame(columns=["case:concept:name", "concept:name", "time:timestamp", "source_table"])

    out = pd.DataFrame()
    out["case:concept:name"] = _clean_project_id(df_src[project_col])
    out["time:timestamp"] = _coerce_ts(df_src[ts_col])
    out["concept:name"] = activity_name
    out["source_table"] = table_name

    # Validation: drop missing case id or invalid timestamps
    out = out.dropna(subset=["case:concept:name", "time:timestamp"])

    # Optional sanity filter: remove extreme timestamps (e.g., year < 1970 or > 2100)
    out = out[(out["time:timestamp"].dt.year >= 1970) & (out["time:timestamp"].dt.year <= 2100)]

    return out


# -----------------------------
# SQL extraction (Project Cycle Process)
# -----------------------------
def read_table(engine: Engine, schema: str, table: str, cols: List[str]) -> pd.DataFrame:
    col_sql = ", ".join([f'"{c}"' for c in cols])
    q = text(f'SELECT {col_sql} FROM "{schema}"."{table}"')
    with engine.connect() as conn:
        df = pd.read_sql(q, conn)
    return df

def get_project_set(df: pd.DataFrame, col: str) -> set[str]:
    if df.empty or col not in df.columns:
        return set()
    s = _clean_project_id(df[col]).dropna()
    return set(s.tolist())

def build_project_cycle_events(engine: Engine, schema: str) -> pd.DataFrame:
    events: List[pd.DataFrame] = []

    # 1) Read core tables first (read only the columns we need)
    kd = read_table(engine, schema, "kd", ["projektnummer", "Auftragsdatum", "erledigt"])
    tk = read_table(engine, schema, "textkopf", ["Projektnummer", "Anlagedatum", "Aenderungsdatum", "druckdatum"])
    rg = read_table(engine, schema, "rgausgang", ["Projektnr", "rgdatum", "druckdatum", "zahldatum"])

    # 2) Compute intersection of case IDs across core workflow tables
    kd_set = get_project_set(kd, "projektnummer")
    tk_set = get_project_set(tk, "Projektnummer")
    rg_set = get_project_set(rg, "Projektnr")

    # Choose your “core workflow” intersection:
    # Option A (strong): appears in ALL three = cleanest traces
    core_projects = kd_set & tk_set & rg_set

    # Option B (less strict): just kd ∩ textkopf (your example)
    # core_projects = kd_set & tk_set

    print(f"[INFO] Project sets: kd={len(kd_set)}, textkopf={len(tk_set)}, rgausgang={len(rg_set)}")
    print(f"[INFO] Core intersection projects={len(core_projects)}")

    # 3) Filter core tables to intersection only
    kd = kd[_clean_project_id(kd["projektnummer"]).isin(core_projects)]
    tk = tk[_clean_project_id(tk["Projektnummer"]).isin(core_projects)]
    rg = rg[_clean_project_id(rg["Projektnr"]).isin(core_projects)]

    # 4) Now create events ONLY from filtered data
    events.append(add_events_from_timestamp(kd, "projektnummer", "Auftragsdatum", "Order/Project Created (kd.Auftragsdatum)", "kd"))
    events.append(add_events_from_timestamp(kd, "projektnummer", "erledigt", "Order/Project Completed (kd.erledigt)", "kd"))

    events.append(add_events_from_timestamp(tk, "Projektnummer", "Anlagedatum", "Document Created (textkopf.Anlagedatum)", "textkopf"))
    events.append(add_events_from_timestamp(tk, "Projektnummer", "druckdatum", "Document Printed (textkopf.druckdatum)", "textkopf"))
    # (Optional: skip Aenderungsdatum to reduce noise)
    # events.append(add_events_from_timestamp(tk, "Projektnummer", "Aenderungsdatum", "Document Updated (textkopf.Aenderungsdatum)", "textkopf"))

    events.append(add_events_from_timestamp(rg, "Projektnr", "rgdatum", "Invoice Created (rgausgang.rgdatum)", "rgausgang"))
    events.append(add_events_from_timestamp(rg, "Projektnr", "zahldatum", "Payment Received (rgausgang.zahldatum)", "rgausgang"))
    # (Optional: skip druckdatum to reduce noise)
    # events.append(add_events_from_timestamp(rg, "Projektnr", "druckdatum", "Invoice Printed (rgausgang.druckdatum)", "rgausgang"))

    # 5) Optional tables (Mahnen, wartvert) — filter using the same core_projects
    try:
        mh = read_table(engine, schema, "Mahnen", ["Projektnr", "Mahndatum", "druckdatum", "zahldatum"])
        mh = mh[_clean_project_id(mh["Projektnr"]).isin(core_projects)]
        events.append(add_events_from_timestamp(mh, "Projektnr", "Mahndatum", "Dunning Issued (Mahnen.Mahndatum)", "Mahnen"))
    except Exception as e:
        print(f"[WARN] Could not read/process table Mahnen: {e}")

    try:
        wv = read_table(engine, schema, "wartvert", ["projektnr", "vertragsbeginn", "gekuendigtzum", "letzterechnung"])
        wv = wv[_clean_project_id(wv["projektnr"]).isin(core_projects)]
        events.append(add_events_from_timestamp(wv, "projektnr", "vertragsbeginn", "Contract Start (wartvert.vertragsbeginn)", "wartvert"))
    except Exception as e:
        print(f"[WARN] Could not read/process table wartvert: {e}")

    df = pd.concat(events, ignore_index=True)
    df = df.drop_duplicates(subset=["case:concept:name", "concept:name", "time:timestamp"])
    df = df.sort_values(["case:concept:name", "time:timestamp", "concept:name"]).reset_index(drop=True)
    return df


def build_project_cycle_events_all(engine: Engine, schema: str) -> pd.DataFrame:
    """
    Project Cycle Process based on tables with project id + timestamps:
      - kd(projektnummer, Auftragsdatum, erledigt)
      - textkopf(Projektnummer, Anlagedatum, Aenderungsdatum, druckdatum)
      - rgausgang(Projektnr, rgdatum, druckdatum, zahldatum)
      - Mahnen(Projektnr, Mahndatum, druckdatum, zahldatum)
      - wartvert(projektnr, vertragsbeginn, gekuendigtzum, letzterechnung)

    Notes:
      - Each timestamp becomes its own event (more informative than 1 event/table).
      - If some columns are absent in your DB variant, those event sets will just be empty.
    """
    events: List[pd.DataFrame] = []

    # --- kd (orders/projects)
    try:
        kd = read_table(engine, schema, "kd", ["projektnummer", "Auftragsdatum", "erledigt"])
        events.append(add_events_from_timestamp(kd, "projektnummer", "Auftragsdatum", "Order/Project Created (kd.Auftragsdatum)", "kd"))
        events.append(add_events_from_timestamp(kd, "projektnummer", "erledigt", "Order/Project Completed (kd.erledigt)", "kd"))
    except Exception as e:
        print(f"[WARN] Could not read/process table kd: {e}")

    # --- textkopf (documents)
    try:
        tk = read_table(engine, schema, "textkopf", ["Projektnummer", "Anlagedatum", "Aenderungsdatum", "druckdatum"])
        events.append(add_events_from_timestamp(tk, "Projektnummer", "Anlagedatum", "Document Created (textkopf.Anlagedatum)", "textkopf"))
        events.append(add_events_from_timestamp(tk, "Projektnummer", "Aenderungsdatum", "Document Updated (textkopf.Aenderungsdatum)", "textkopf"))
        events.append(add_events_from_timestamp(tk, "Projektnummer", "druckdatum", "Document Printed (textkopf.druckdatum)", "textkopf"))
    except Exception as e:
        print(f"[WARN] Could not read/process table textkopf: {e}")

    # --- rgausgang (outgoing invoices)
    try:
        rg = read_table(engine, schema, "rgausgang", ["Projektnr", "rgdatum", "druckdatum", "zahldatum"])
        events.append(add_events_from_timestamp(rg, "Projektnr", "rgdatum", "Invoice Created (rgausgang.rgdatum)", "rgausgang"))
        events.append(add_events_from_timestamp(rg, "Projektnr", "druckdatum", "Invoice Printed (rgausgang.druckdatum)", "rgausgang"))
        events.append(add_events_from_timestamp(rg, "Projektnr", "zahldatum", "Payment Received (rgausgang.zahldatum)", "rgausgang"))
    except Exception as e:
        print(f"[WARN] Could not read/process table rgausgang: {e}")

    # --- Mahnen (dunning/reminders)
    try:
        mh = read_table(engine, schema, "Mahnen", ["Projektnr", "Mahndatum", "druckdatum", "zahldatum"])
        events.append(add_events_from_timestamp(mh, "Projektnr", "Mahndatum", "Dunning Issued (Mahnen.Mahndatum)", "Mahnen"))
        events.append(add_events_from_timestamp(mh, "Projektnr", "druckdatum", "Dunning Printed (Mahnen.druckdatum)", "Mahnen"))
        events.append(add_events_from_timestamp(mh, "Projektnr", "zahldatum", "Payment Posted (Mahnen.zahldatum)", "Mahnen"))
    except Exception as e:
        print(f"[WARN] Could not read/process table Mahnen: {e}")

    # --- wartvert (maintenance contracts)
    try:
        wv = read_table(engine, schema, "wartvert", ["projektnr", "vertragsbeginn", "gekuendigtzum", "letzterechnung"])
        events.append(add_events_from_timestamp(wv, "projektnr", "vertragsbeginn", "Contract Start (wartvert.vertragsbeginn)", "wartvert"))
        events.append(add_events_from_timestamp(wv, "projektnr", "letzterechnung", "Last Contract Invoice (wartvert.letzterechnung)", "wartvert"))
        events.append(add_events_from_timestamp(wv, "projektnr", "gekuendigtzum", "Contract Cancelled (wartvert.gekuendigtzum)", "wartvert"))
    except Exception as e:
        print(f"[WARN] Could not read/process table wartvert: {e}")

    # Combine + final clean
    if not events:
        raise RuntimeError("No events extracted. Check schema/table names and connection.")

    df = pd.concat(events, ignore_index=True)

    # De-dup identical events (same case, activity, timestamp)
    df = df.drop_duplicates(subset=["case:concept:name", "concept:name", "time:timestamp"])

    # Sort per PM4Py best practice
    df = df.sort_values(["case:concept:name", "time:timestamp", "concept:name"], ascending=True).reset_index(drop=True)

    return df


# -----------------------------
# PM4Py pipeline
# -----------------------------
def run_heuristics_miner_and_save(df_events: pd.DataFrame, out_dir: Path, out_format: str = "png") -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)

    # PM4Py expects specific keys + datetime dtype
    df_events = dataframe_utils.convert_timestamp_columns_in_df(df_events)

    # Ensure correct columns
    required = {"case:concept:name", "concept:name", "time:timestamp"}
    missing = required - set(df_events.columns)
    if missing:
        raise ValueError(f"Event DF missing required columns: {missing}")

    # Convert to EventLog
    df_pm = df_events[["case:concept:name", "concept:name", "time:timestamp"]].copy()
    df_pm = dataframe_utils.convert_timestamp_columns_in_df(df_pm)
    df_pm = df_pm.sort_values(["case:concept:name", "time:timestamp"])

    event_log = log_converter.apply(
        df_pm,
        parameters={
            log_converter.Variants.TO_EVENT_LOG.value.Parameters.CASE_ID_KEY: "case:concept:name"
        },
        variant=log_converter.Variants.TO_EVENT_LOG,
    )

    # ===============================
    # Heunetrics Miner
    # ===============================    

    params = {
    #    heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.9,
    #    heuristics_miner.Variants.CLASSIC.value.Parameters.MIN_DFG_OCCURRENCES: 100,
    #    heuristics_miner.Variants.CLASSIC.value.Parameters.MIN_ACT_COUNT: 30,
    }

    heu_result = heuristics_miner.apply_heu(event_log, parameters=params)
    heu_net = heu_result[0] if isinstance(heu_result, tuple) else heu_result

    # Visualize + save
    gviz = hn_vis.apply(heu_net)

    graph_path = out_dir / f"project_cycle_heuristics.{out_format.lower()}"
    hn_vis.save(gviz, str(graph_path))
    print(f"[INFO] Saved Heuristics graph: {graph_path}")

    # ===============================
    # Full DFG
    # ===============================
    
    dfg = dfg_discovery.apply(event_log)

    start_activities = start_activities_get.get_start_activities(event_log)
    end_activities = end_activities_get.get_end_activities(event_log)
    activities_count = attr_get.get_attribute_values(event_log, "concept:name") 
    
    dfg_gviz = dfg_vis.apply(
        dfg,
        log=event_log,
        variant=dfg_vis.Variants.FREQUENCY,
        parameters={
            dfg_vis.Variants.FREQUENCY.value.Parameters.START_ACTIVITIES: start_activities,
            dfg_vis.Variants.FREQUENCY.value.Parameters.END_ACTIVITIES: end_activities,
        },
    )
    
    dfg_path = out_dir / f"project_cycle_dfg_full.{out_format}"
    dfg_vis.save(dfg_gviz, str(dfg_path))
    
    print(f"[INFO] Saved Full DFG graph: {dfg_path}")
    
    
    # ===============================
    # Filtered DFG (dominant transitions)
    # ===============================

    percentage = 0.1
    
    #dfg_filt = dfg_filtering.filter_dfg_on_activities_percentage(dfg, 0.3)
    dfg_filt, start_filt, end_filt, actcount_filt = dfg_filtering.filter_dfg_on_paths_percentage(
        dfg,
        start_activities,
        end_activities,
        activities_count,
        percentage,
    )
    
    dfg_filt_gviz = dfg_vis.apply(
        dfg_filt,
        log=event_log,
        variant=dfg_vis.Variants.FREQUENCY,
        parameters={
            dfg_vis.Variants.FREQUENCY.value.Parameters.START_ACTIVITIES: start_filt,
            dfg_vis.Variants.FREQUENCY.value.Parameters.END_ACTIVITIES: end_filt,
        },
    )
    
    dfg_filt_path = out_dir / f"project_cycle_dfg_filtered.{out_format}"
    dfg_vis.save(dfg_filt_gviz, str(dfg_filt_path))
    
    print(f"[INFO] Saved Filtered DFG graph: {dfg_filt_path}")

    # Also save the event log as CSV for debugging
    csv_path = out_dir / "project_cycle_event_log.csv"
    df_events.to_csv(csv_path, index=False)

    return graph_path, csv_path


# -----------------------------
# Main
# -----------------------------
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Project Cycle Process → Heuristics Miner (PM4Py)")
    p.add_argument("--db-host", default=os.getenv("PGHOST", "localhost"))
    p.add_argument("--db-port", type=int, default=int(os.getenv("PGPORT", "5432")))
    p.add_argument("--db-name", default=os.getenv("PGDATABASE", "postgres"))
    p.add_argument("--db-user", default=os.getenv("PGUSER", "postgres"))
    p.add_argument("--db-pass", default=os.getenv("PGPASSWORD", "postgres"))
    p.add_argument("--schema", default="public")
    p.add_argument("--out-dir", default="./out")
    p.add_argument("--format", default="png", choices=["png", "svg"])
    return p.parse_args()


def main():
    args = parse_args()
    out_dir = Path(args.out_dir)

    print("[INFO] Connecting to Postgres…")
    engine = make_engine(args.db_host, args.db_port, args.db_name, args.db_user, args.db_pass)

    print("[INFO] Extracting Project Cycle Process events…")
    df_events = build_project_cycle_events(engine, args.schema)

    print(f"[INFO] Extracted {len(df_events):,} events across {df_events['case:concept:name'].nunique():,} cases.")
    if df_events.empty:
        raise RuntimeError("Event log is empty after preprocessing. Check timestamps/project ids.")

    print("[INFO] Running Heuristics Miner + saving graph…")
    graph_path, csv_path = run_heuristics_miner_and_save(df_events, out_dir, args.format)

    print("[DONE] Saved:")
    print(f"  - Graph: {graph_path}")
    print(f"  - Event log CSV: {csv_path}")


if __name__ == "__main__":
    main()
