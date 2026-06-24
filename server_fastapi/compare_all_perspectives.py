"""
Full comparison table: Handcrafted vs. Auto-detected event logs
for all process perspectives — Client A (PostgreSQL) + Client B (Firebird).

Metrics per perspective pair:
  Cases, Events, Activities, Variants, Duration mean (days), Zero-duration %

Output: comparison_table.png

Run from server_fastapi/:
    python compare_all_perspectives.py
"""
from __future__ import annotations

import os, sys, warnings
sys.path.insert(0, os.path.dirname(__file__))
warnings.filterwarnings("ignore")

import pandas as pd
import numpy as np
import pm4py
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.filtering.log.variants import variants_filter

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

from app.pm.pm_handcrafted       import build_event_log as build_hc_ks
from app.pm.pm_handcrafted       import _REGISTRY as KS_REGISTRY
from app.pm.perspective_eventlog import build_event_log as build_auto
from app.db.connection           import get_connection
from app.db.firebird_schema      import _run_isql, _parse_isql_output
from app.db                      import artifacts as _artifacts

# ── Perspective pairs ─────────────────────────────────────────────────────────

KS_PAIRS = [
    # (hc_id,               short_label,                    auto_id,      case_col)
    ("pm_ar_invoice",       "AR Invoice Lifecycle",         "invoice",    "rnummer"),
    ("pm_project_delivery", "Project Delivery",             "object",     "objektnr"),
    ("pm_quote_to_order",   "Quote-to-Order",               "document",   "dokumentnr"),
    ("pm_supplier_payment", "Supplier Payment (AP)",        None,         "ilfdnr"),
    ("pm_workforce",        "Workforce Time Tracking",      None,         "mitarbeiter"),
    ("pm_procurement",      "Procurement / Goods Receipt",  "material",   "artikelnr"),
]

GB_PAIRS = [
    ("pm_client_b_order_status",     "Order Status Changes",         "fk_order",       "ORD_ID"),
    ("pm_client_b_order_type",       "Order Type Changes",           "fk_order",       "ORD_ID"),
    ("pm_client_b_order_lifecycle",  "Order Status + Type",          "fk_order",       "ORD_ID"),
    ("pm_client_b_ar_invoice",       "AR Invoice (Dunning)",         "fk_invoice",     "CIN_ID"),
    ("pm_client_b_ap_invoice",       "AP Invoice (Cash Discount)",   "fk_srv_invoice", "SIN_ID"),
    ("pm_client_b_procurement",      "Procurement Chain",            "fk_ons",         "ONS_ID"),
    ("pm_client_b_workforce",        "Daily Workforce Tracking",     "fk_employee",    "EMP_ID"),
    ("pm_client_b_field_craftsman",  "Field Craftsman Activity",     "fk_order",       "ORD_ID"),
    ("pm_client_b_delivery_billing", "Delivery → Invoice → Pay",    "fk_order",       "ORD_ID"),
]

# ── Metric helpers ────────────────────────────────────────────────────────────

def to_pm4py(df: pd.DataFrame):
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df.dropna(subset=["timestamp"])
    df = pm4py.format_dataframe(df, case_id="project_id",
                                activity_key="activity",
                                timestamp_key="timestamp")
    return log_converter.apply(df)


def compute_metrics(df: pd.DataFrame) -> dict:
    if df is None or df.empty:
        return None
    df = df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts"])
    if df.empty:
        return None

    cases      = int(df["project_id"].nunique())
    events     = int(len(df))
    activities = int(df["activity"].nunique())

    # variant count
    try:
        log      = to_pm4py(df)
        variants = len(variants_filter.get_variants(log))
    except Exception:
        variants = -1

    # case duration
    spans = df.groupby("project_id")["ts"].agg(["min", "max"])
    spans["dur"] = (spans["max"] - spans["min"]).dt.total_seconds() / 86400
    dur_mean = round(spans["dur"].mean(), 1)

    # zero-duration %
    zero = int((spans["dur"] == 0).sum())
    zero_pct = round(zero / cases * 100, 1) if cases else 0.0

    return {
        "cases":      cases,
        "events":     events,
        "activities": activities,
        "variants":   variants,
        "dur_mean":   dur_mean,
        "zero_pct":   zero_pct,
    }


def fmt(v, key):
    if v is None:
        return "—"
    val = v.get(key)
    if val is None:
        return "—"
    if key == "zero_pct":
        return f"{val:.1f}%"
    if key == "dur_mean":
        return f"{val:,.1f}"
    if isinstance(val, int):
        return f"{val:,}"
    return str(val)


# ── Firebird auto-detected builder ───────────────────────────────────────────

_JUNK_TS = {pd.Timestamp("1899-12-30"), pd.Timestamp("1900-01-01"),
            pd.Timestamp("1900-01-02")}

def _fb_clean(ts_raw) -> pd.Timestamp | None:
    if ts_raw is None:
        return None
    s = str(ts_raw).strip()
    if s in ("", "<null>"):
        return None
    try:
        t = pd.Timestamp(s)
    except Exception:
        return None
    if t in _JUNK_TS or t.year < 2000 or t.year > 2040:
        return None
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _fb_qry(conn, sql: str) -> list[dict]:
    params = dict(container=conn.container, host=conn.host, port=conn.port,
                  db_path=conn.db_path, user=conn.user, password=conn.password)
    output = _run_isql(sql, **params)
    cols, rows = _parse_isql_output(output)
    if not cols:
        return []
    # Firebird uppercases unquoted aliases (PROJECT_ID, TS) — normalise to lowercase
    lower_cols = [c.lower() for c in cols]
    return [dict(zip(lower_cols, row)) for row in rows]


def build_auto_client_b(perspective_id: str,
                         max_tables: int = 20,
                         rows_per_query: int = 200_000) -> pd.DataFrame:
    """
    Build an auto-detected event log for a Client B (Firebird) perspective.

    perspective_eventlog.build_event_log() silently fails for Firebird because
    it uses pd.read_sql() on a PostgreSQL connection. This version uses the
    same isql subprocess path as the handcrafted Client B builders.

    Tables are capped at max_tables to keep runtime bounded (fk_order has 42).
    """
    # Load the perspective spec from the Client B artifact
    persp = None
    data = _artifacts.latest_artifact("perspectives.json", partner="client_b")
    if isinstance(data, list):
        persp = next((p for p in data if p.get("perspective_id") == perspective_id), None)
    if persp is None:
        raise ValueError(f"Perspective '{perspective_id}' not found in Client B artifact")

    conn = get_connection(engine="firebird")
    frames = []
    tables_done = 0

    for at in persp.get("activity_tables", []):
        if tables_done >= max_tables:
            break
        # Strip "firebird." schema prefix — Firebird SQL uses bare table names
        raw_table = at["table"]
        table = raw_table.split(".")[-1]
        case_col = at["case_id_column"]

        for ev in at.get("events", []):
            ts_col   = ev.get("timestamp_column")
            activity = ev.get("activity")
            if not ts_col or not activity:
                continue
            sql = (
                f"SELECT FIRST {rows_per_query} "
                f'"{case_col}" AS project_id, '
                f'"{ts_col}" AS ts '
                f'FROM "{table}" '
                f'WHERE "{case_col}" IS NOT NULL AND "{ts_col}" IS NOT NULL'
            )
            try:
                rows = _fb_qry(conn, sql)
            except Exception as exc:
                print(f"    [FB-auto] skip {table}.{ts_col}: {exc}")
                continue
            if not rows:
                continue
            events = []
            for r in rows:
                t = _fb_clean(r.get("ts"))
                if t is None:
                    continue
                events.append({
                    "project_id": str(r.get("project_id", "")),
                    "activity":   activity,
                    "timestamp":  t.strftime("%Y-%m-%d %H:%M:%S") + "+0000",
                })
            if events:
                frames.append(pd.DataFrame(events))

        tables_done += 1

    conn.close()

    if not frames:
        return pd.DataFrame(columns=["project_id", "activity", "timestamp"])
    return pd.concat(frames, ignore_index=True)


# ── Build one row pair ────────────────────────────────────────────────────────

def build_row(hc_id: str, label: str, auto_id: str | None,
              hc_builder, auto_cache: dict) -> tuple[dict, dict]:
    """Return (hc_metrics, auto_metrics). Either may be None on failure."""
    # Handcrafted
    hc_m = None
    try:
        df_hc = hc_builder(hc_id)
        hc_m  = compute_metrics(df_hc)
        print(f"  [HC ] {hc_id}: {hc_m['cases']} cases, {hc_m['events']} events")
    except Exception as e:
        print(f"  [HC ] {hc_id}: FAILED — {e}")

    # Auto-detected
    auto_m = None
    if auto_id is None:
        print(f"  [Auto] {hc_id}: no auto perspective")
    elif auto_id in auto_cache:
        auto_m = auto_cache[auto_id]
        status = f"{auto_m['cases']} cases" if auto_m else "empty"
        print(f"  [Auto] {auto_id}: (cached) {status}")
    else:
        try:
            df_au = build_auto(auto_id)
            auto_m = compute_metrics(df_au)
            auto_cache[auto_id] = auto_m
            if auto_m:
                print(f"  [Auto] {auto_id}: {auto_m['cases']} cases, {auto_m['events']} events")
            else:
                print(f"  [Auto] {auto_id}: empty log")
        except Exception as e:
            print(f"  [Auto] {auto_id}: FAILED — {e}")
            auto_cache[auto_id] = None

    return hc_m, auto_m


# ── PNG rendering ─────────────────────────────────────────────────────────────

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch

# Colour palette
C_HEADER_DARK = "#1e3a5f"
C_HEADER_MID  = "#2e6da4"
C_HC          = "#dbeafe"
C_AUTO_GOOD   = "#d1fae5"
C_AUTO_WARN   = "#fef3c7"
C_AUTO_BAD    = "#fecaca"
C_AUTO_NA     = "#ececec"
C_TEXT_LIGHT  = "#ffffff"
C_TEXT_DARK   = "#111827"
C_BORDER      = "#94a3b8"

# Column definitions: (header text, relative width fraction)
COLS = [
    ("Perspective",        0.26),
    ("Source",             0.07),
    ("Cases",              0.09),
    ("Events",             0.10),
    ("Activities",         0.08),
    ("Variants",           0.08),
    ("Dur. Mean\n(days)",  0.10),
    ("Zero-Dur %",         0.09),
]
COL_KEYS = ["label", "source", "cases", "events",
            "activities", "variants", "dur_mean", "zero_pct"]


def _auto_colour(hc_m, auto_m, key):
    if auto_m is None or hc_m is None:
        return C_AUTO_NA
    if key == "cases":
        r = auto_m["cases"] / max(hc_m["cases"], 1)
        return C_AUTO_BAD if r > 3 else C_AUTO_WARN if r > 1.5 else C_AUTO_GOOD
    if key == "zero_pct":
        z = auto_m["zero_pct"]
        return C_AUTO_BAD if z > 15 else C_AUTO_WARN if z > 5 else C_AUTO_GOOD
    if key == "variants":
        r = auto_m["variants"] / max(hc_m["variants"], 1)
        return C_AUTO_BAD if r > 5 else C_AUTO_WARN if r > 2.5 else C_AUTO_GOOD
    if key == "dur_mean":
        r = auto_m["dur_mean"] / max(hc_m["dur_mean"], 0.01)
        return C_AUTO_BAD if r > 10 else C_AUTO_WARN if r > 3 else C_AUTO_GOOD
    return C_AUTO_GOOD


def _cell_text(m, key):
    if m is None:
        return "N/A"
    val = m.get(key)
    if val is None:
        return "N/A"
    if key == "zero_pct":
        return f"{val:.1f}%"
    if key == "dur_mean":
        return f"{val:,.1f}"
    if isinstance(val, int):
        return f"{val:,}"
    return str(val)


def make_png(ks_row_data, gb_row_data, out_path="comparison_table.png"):
    # ── layout constants (all in inches) ─────────────────────────────────────
    FIG_W     = 20.0
    ROW_H     = 0.36   # data row height
    SEC_H     = 0.44   # section banner height
    HDR_H     = 0.44   # column header height
    PAD_TOP   = 0.70   # space for title
    PAD_BOT   = 1.10   # space for legend + footnote
    PAD_SIDES = 0.18

    # count rows
    def n_rows(pairs):
        return sum(2 if r["auto_id"] is not None else 1 for r in pairs)

    total_data_rows = n_rows(ks_row_data) + n_rows(gb_row_data)
    table_h = SEC_H * 2 + HDR_H * 2 + total_data_rows * ROW_H
    fig_h   = PAD_TOP + table_h + PAD_BOT

    fig = plt.figure(figsize=(FIG_W, fig_h), facecolor="white")

    # one axes covering the table area
    ax = fig.add_axes([
        PAD_SIDES / FIG_W,
        PAD_BOT / fig_h,
        1 - 2 * PAD_SIDES / FIG_W,
        table_h / fig_h,
    ])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, table_h)
    ax.axis("off")

    # precompute column x positions from fractional widths
    col_fracs = [w for _, w in COLS]
    total_w   = sum(col_fracs)
    col_x     = []
    cx = 0
    for w in col_fracs:
        col_x.append(cx / total_w)
        cx += w
    col_x.append(1.0)   # right edge sentinel
    col_widths = [col_x[i+1] - col_x[i] for i in range(len(COLS))]

    def draw_row_cells(y_bottom, row_h, cells):
        """cells: list of (text, bg_colour, ha, fontsize, bold)"""
        for i, (txt, bg, ha, fs, bold) in enumerate(cells):
            x0 = col_x[i]
            w  = col_widths[i]
            ax.add_patch(plt.Rectangle(
                (x0, y_bottom), w, row_h,
                color=bg, ec=C_BORDER, lw=0.4, transform=ax.transData, clip_on=False))
            tx = x0 + 0.006 if ha == "left" else x0 + w / 2
            ax.text(tx, y_bottom + row_h / 2, txt,
                    ha=ha, va="center", fontsize=fs,
                    fontweight="bold" if bold else "normal",
                    color=C_TEXT_DARK if bg not in (C_HEADER_DARK, C_HEADER_MID)
                          else C_TEXT_LIGHT,
                    clip_on=False)

    def draw_section(y, label):
        ax.add_patch(plt.Rectangle(
            (0, y), 1.0, SEC_H,
            color=C_HEADER_DARK, ec=C_BORDER, lw=0.4,
            transform=ax.transData, clip_on=False))
        ax.text(0.010, y + SEC_H / 2, label,
                ha="left", va="center", fontsize=10, fontweight="bold",
                color=C_TEXT_LIGHT, clip_on=False)

    def draw_colheader(y):
        for i, (name, _) in enumerate(COLS):
            x0 = col_x[i]; w = col_widths[i]
            ax.add_patch(plt.Rectangle(
                (x0, y), w, HDR_H,
                color=C_HEADER_MID, ec=C_BORDER, lw=0.4,
                transform=ax.transData, clip_on=False))
            ax.text(x0 + w / 2, y + HDR_H / 2, name,
                    ha="center", va="center", fontsize=8.5, fontweight="bold",
                    color=C_TEXT_LIGHT, multialignment="center", clip_on=False)

    # draw top-down; y starts at top of table area
    y = table_h

    for section_label, pairs in [
        ("Client A (PostgreSQL — Client A)  ·  6 Perspectives", ks_row_data),
        ("Client B (Firebird legacy ERP)  ·  9 Perspectives",    gb_row_data),
    ]:
        y -= SEC_H
        draw_section(y, section_label)

        y -= HDR_H
        draw_colheader(y)

        for r in pairs:
            hc_m   = r["hc_m"]
            auto_m = r.get("auto_m")
            auto_id = r.get("auto_id")

            # HC row
            y -= ROW_H
            cells = []
            for i, (_, key) in enumerate(zip(COLS, COL_KEYS)):
                if key == "label":
                    cells.append((r["label"], C_HC, "left", 8.5, True))
                elif key == "source":
                    cells.append(("HC", C_HC, "center", 8.0, True))
                else:
                    cells.append((_cell_text(hc_m, key), C_HC, "center", 8.5, False))
            draw_row_cells(y, ROW_H, cells)

            # Auto row (only if there's a match)
            if auto_id is not None:
                y -= ROW_H
                cells = []
                for i, (_, key) in enumerate(zip(COLS, COL_KEYS)):
                    if key == "label":
                        cells.append((f"  ↳ {auto_id}", C_AUTO_NA, "left", 7.8, False))
                    elif key == "source":
                        cells.append(("Auto", C_AUTO_NA, "center", 8.0, False))
                    else:
                        bg = _auto_colour(hc_m, auto_m, key)
                        cells.append((_cell_text(auto_m, key), bg, "center", 8.5, False))
                draw_row_cells(y, ROW_H, cells)

    # ── Title ─────────────────────────────────────────────────────────────────
    fig.text(0.5, 1 - 0.10 / fig_h,
             "Handcrafted vs. Auto-detected Process Perspectives",
             ha="center", va="top", fontsize=14, fontweight="bold",
             color=C_HEADER_DARK)
    fig.text(0.5, 1 - 0.38 / fig_h,
             "Client A (PostgreSQL — Client A)  ·  Client B (Firebird legacy ERP)",
             ha="center", va="top", fontsize=10, color="#374151")

    # ── Legend ────────────────────────────────────────────────────────────────
    legend_ax = fig.add_axes([PAD_SIDES / FIG_W, 0.32 / fig_h,
                               0.55, 0.55 / fig_h])
    legend_ax.axis("off")
    patches = [
        mpatches.Patch(color=C_HC,        label="Handcrafted (HC) — domain-expert SQL, validated against real ERP data"),
        mpatches.Patch(color=C_AUTO_GOOD,  label="Auto-detected: comparable to HC  (cases <1.5×, zero-dur <5%)"),
        mpatches.Patch(color=C_AUTO_WARN,  label="Auto-detected: moderately worse   (cases 1.5–3×, or zero-dur 5–15%)"),
        mpatches.Patch(color=C_AUTO_BAD,   label="Auto-detected: significantly degraded  (cases >3×, or zero-dur >15%)"),
        mpatches.Patch(color=C_AUTO_NA,    label="No auto match  /  Firebird cursor unsupported (N/A)"),
    ]
    legend_ax.legend(handles=patches, loc="center left", fontsize=8.5,
                     framealpha=0.95, ncol=1, borderpad=0.8)

    # ── Footnote ──────────────────────────────────────────────────────────────
    fig.text(PAD_SIDES / FIG_W, 0.04 / fig_h,
        "Notes:  "
        "Dur. Mean = average calendar days between first and last event per case.  "
        "Zero-Dur % = fraction of cases where every event shares the same timestamp (structural noise).  "
        "Client B auto-detected logs built via Firebird isql subprocess (capped at 20 of up to 42 activity tables per perspective).  "
        "N/A = no auto perspective match or empty result after all table queries failed.",
        ha="left", va="bottom", fontsize=7.5, color="#6b7280",
        wrap=True, style="italic")

    plt.savefig(out_path, dpi=150, bbox_inches="tight",
                facecolor="white", edgecolor="none")
    plt.close()
    print(f"\nSaved → {out_path}")


# ── Main ──────────────────────────────────────────────────────────────────────

def run():
    auto_cache: dict = {}

    # ── Client A ──────────────────────────────────────────────────────────────────
    print("\n" + "="*60)
    print("Client A PERSPECTIVES")
    print("="*60)
    ks_row_data = []
    for hc_id, label, auto_id, case_col in KS_PAIRS:
        print(f"\n[{hc_id}]")
        hc_m, auto_m = build_row(hc_id, label, auto_id, build_hc_ks, auto_cache)
        ks_row_data.append({
            "label":   label,
            "hc_id":   hc_id,
            "auto_id": auto_id,
            "hc_m":    hc_m,
            "auto_m":  auto_m,
        })

    # ── Client B ─────────────────────────────────────────────────────────────
    print("\n" + "="*60)
    print("CLIENT B PERSPECTIVES")
    print("="*60)

    try:
        from app.pm.pm_handcrafted_client_b import build_event_log as build_hc_gb
        gb_available = True
    except Exception as e:
        print(f"  Client B module unavailable: {e}")
        gb_available = False

    gb_row_data = []
    for hc_id, label, auto_id, case_col in GB_PAIRS:
        print(f"\n[{hc_id}]")
        hc_m = None
        if gb_available:
            try:
                df_hc = build_hc_gb(hc_id)
                hc_m  = compute_metrics(df_hc)
                if hc_m:
                    print(f"  [HC ] {hc_id}: {hc_m['cases']} cases, {hc_m['events']} events")
                else:
                    print(f"  [HC ] {hc_id}: empty log")
            except Exception as e:
                print(f"  [HC ] {hc_id}: FAILED — {e}")

        # Client B auto-detected: use Firebird-aware builder
        auto_m = None
        if auto_id is not None:
            if auto_id in auto_cache:
                auto_m = auto_cache[auto_id]
                status = f"{auto_m['cases']} cases" if auto_m else "empty/failed"
                print(f"  [Auto] {auto_id}: (cached) {status}")
            else:
                try:
                    print(f"  [Auto] {auto_id}: building via Firebird isql (capped at 20 tables)…")
                    df_au = build_auto_client_b(auto_id, max_tables=20)
                    auto_m = compute_metrics(df_au)
                    auto_cache[auto_id] = auto_m
                    if auto_m:
                        print(f"  [Auto] {auto_id}: {auto_m['cases']} cases, {auto_m['events']} events")
                    else:
                        print(f"  [Auto] {auto_id}: empty log after Firebird queries")
                except Exception as e:
                    print(f"  [Auto] {auto_id}: FAILED — {e}")
                    auto_cache[auto_id] = None

        gb_row_data.append({
            "label":   label,
            "hc_id":   hc_id,
            "auto_id": auto_id,
            "hc_m":    hc_m,
            "auto_m":  auto_m,
        })

    # ── Print text summary ────────────────────────────────────────────────────
    print("\n" + "="*60)
    print("TEXT SUMMARY TABLE")
    print("="*60)

    header = f"{'Perspective':<35} {'Src':>4} {'Cases':>8} {'Events':>9} {'Act':>5} {'Var':>6} {'Dur(d)':>8} {'Zero%':>7}"
    sep    = "-" * len(header)

    for section_label, row_data in [("Client A", ks_row_data), ("Client B", gb_row_data)]:
        print(f"\n  ── {section_label} ──")
        print(header)
        print(sep)
        for r in row_data:
            def v(m, k):
                if m is None: return "N/A"
                val = m.get(k)
                if val is None: return "N/A"
                if k == "zero_pct": return f"{val:.1f}%"
                if k == "dur_mean": return f"{val:,.1f}"
                return f"{val:,}"
            lbl  = r["label"]
            hc   = r["hc_m"]
            auto = r["auto_m"]
            auto_lbl = r["auto_id"] or "—"
            print(f"  {'HC: '+lbl:<33} {'HC':>4} {v(hc,'cases'):>8} {v(hc,'events'):>9} {v(hc,'activities'):>5} {v(hc,'variants'):>6} {v(hc,'dur_mean'):>8} {v(hc,'zero_pct'):>7}")
            if r["auto_id"] is not None:
                print(f"  {'  → '+auto_lbl:<33} {'Auto':>4} {v(auto,'cases'):>8} {v(auto,'events'):>9} {v(auto,'activities'):>5} {v(auto,'variants'):>6} {v(auto,'dur_mean'):>8} {v(auto,'zero_pct'):>7}")

    # ── Generate PNG ──────────────────────────────────────────────────────────
    print("\nGenerating PNG...")
    out = os.path.join(os.path.dirname(__file__), "comparison_table.png")
    make_png(ks_row_data, gb_row_data, out)


if __name__ == "__main__":
    run()
