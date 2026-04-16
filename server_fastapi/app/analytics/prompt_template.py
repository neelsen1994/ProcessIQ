"""
Build an LLM prompt (German, markdown-oriented) from a report bundle.

Deliberately keeps numbers compact and truncates long lists so the full prompt
fits into the context window even for wide schemas.
"""
from __future__ import annotations

from typing import Any, Dict, List


def _fmt_num(v: Any, digits: int = 2) -> str:
    if v is None:
        return "n/a"
    try:
        f = float(v)
        if abs(f) >= 1000:
            return f"{f:,.0f}"
        return f"{f:.{digits}f}"
    except (TypeError, ValueError):
        return str(v)


def _top(items: List[Dict[str, Any]], n: int = 5) -> List[Dict[str, Any]]:
    return list(items)[:n]


def _bullets(rows: List[str]) -> str:
    return "\n".join(f"- {r}" for r in rows) if rows else "- (keine)"


def _bottleneck_section(bn: Dict[str, Any]) -> str:
    by_act = _top(bn.get("by_activity", []), 5)
    rows = [
        f"**{b['activity']}** — Ø {b['avg_waiting_days']} Tage "
        f"(Schwelle {b['threshold_days']}, {b['frequency']}×, Impact {b['impact_factor']})"
        for b in by_act
    ]
    return _bullets(rows)


def _connections_section(conn: Dict[str, Any]) -> str:
    strong = _top(conn.get("strong", []), 5)
    rows = [
        f"{c['from']} → {c['to']} (Stärke {c['strength']})"
        for c in strong
    ]
    return _bullets(rows)


def _loops_section(loops: List[Dict[str, Any]]) -> str:
    return _bullets([
        f"{lp.get('activity')} ({lp.get('type','loop')}, Stärke {lp.get('strength')})"
        for lp in _top(loops, 5)
    ])


def _variants_section(var: Dict[str, Any]) -> str:
    return _bullets([
        f"{v['count']}× — {' → '.join(v['variant'])}"
        for v in _top(var.get("top_variants", []), 5)
    ])


def _bi_section(bi: Dict[str, Any]) -> str:
    per_table = _top(bi.get("per_table", []), 8)
    rows = []
    for t in per_table:
        top_m = _top(t.get("measures", []), 3)
        measures_str = ", ".join(
            f"Σ{m['label']}={_fmt_num(m['sum'])}" for m in top_m if m.get("sum") is not None
        )
        rows.append(
            f"**{t['table']}** ({t['row_count']:,} Zeilen)"
            + (f" — {measures_str}" if measures_str else "")
        )
    return _bullets(rows)


def _dq_section(dq: Dict[str, Any]) -> str:
    log_dq = dq.get("log", {})
    worst_sources = sorted(
        dq.get("sources", []),
        key=lambda r: r.get("null_timestamp_ratio", 0),
        reverse=True,
    )[:5]
    lines = [
        f"Einzel-Event-Fälle: {log_dq.get('single_event_cases', 0)}",
        f"Fälle mit Reihenfolgefehlern: {log_dq.get('out_of_order_cases', 0)}",
        f"Doppelte Events: {log_dq.get('duplicate_events', 0)}",
    ]
    if worst_sources:
        lines.append("Höchste NULL-Zeitstempel-Raten:")
        for s in worst_sources:
            lines.append(
                f"  · {s['table']}.{s['timestamp_column']} — "
                f"{_fmt_num(s['null_timestamp_ratio']*100, 1)}% NULL"
            )
    return _bullets(lines)


def _language_directive(lang: str) -> str:
    if lang == "en":
        return (
            "CRITICAL LANGUAGE RULE: Write the ENTIRE report in English. "
            "All headings, prose, bullet points, and table text must be in English. "
            "Translate any German terms (including the headings, activity names where "
            "reasonable, and section titles below) to English in your output. "
            "Do NOT respond in German under any circumstance."
        )
    return (
        "CRITICAL LANGUAGE RULE: Schreibe den GESAMTEN Bericht auf Deutsch. "
        "Alle Überschriften, Fließtext, Aufzählungen und Tabellentexte müssen auf Deutsch sein. "
        "Antworte NICHT auf Englisch."
    )


def build_report_prompt(bundle: Dict[str, Any], language: str = "de") -> str:
    lang = "en" if (language or "de").lower().startswith("en") else "de"
    directive = _language_directive(lang)
    persp = bundle.get("perspective", {})
    ov = bundle.get("overview", {})
    ck = bundle.get("case_kpis", {})

    overview = (
        f"- Perspektive: **{persp.get('label') or persp.get('perspective_id')}** "
        f"(Case-ID: `{persp.get('case_id_column')}`)\n"
        f"- Fälle insgesamt: **{ov.get('total_cases', 0):,}**\n"
        f"- Events insgesamt: **{ov.get('total_events', 0):,}**\n"
        f"- Aktivitäten: {ov.get('n_activities', 0)} | Varianten: {ov.get('n_variants', 0)}\n"
        f"- Ø Falldauer: {_fmt_num(ck.get('avg_case_duration_days'))} Tage "
        f"(Median {_fmt_num(ck.get('median_case_duration_days'))}, "
        f"P95 {_fmt_num(ck.get('p95_case_duration_days'))})"
    )

    lang_label = "English" if lang == "en" else "Deutsch"
    prompt = f"""{directive}

Du bist Prozessanalyst. Erstelle einen klaren, strukturierten Management-Bericht
auf {lang_label} (Markdown) basierend auf den folgenden Prozess- und BI-Metriken.
Schreibe nüchtern, konkret, ohne Floskeln. Priorisiere: (1) Engpässe und ihre
Geschäftswirkung, (2) auffällige Varianten/Schleifen, (3) Datenqualität.

# Übersicht
{overview}

# Top-Engpässe (nach Impact)
{_bottleneck_section(bundle.get("bottlenecks", {}))}

# Häufigste Varianten
{_variants_section(bundle.get("variants", {}))}

# Starke Abhängigkeiten (Heuristics Net)
{_connections_section(bundle.get("connections", {}))}

# Schleifen / Wiederholungen
{_loops_section(bundle.get("loops", []))}

# BI-Kennzahlen (pro Tabelle, Top 8)
{_bi_section(bundle.get("bi", {}))}

# Datenqualität
{_dq_section(bundle.get("data_quality", {}))}

---
Struktur des Berichts:
1. **Executive Summary** (3–5 Sätze: Gesamtbild, größter Hebel)
2. **Prozesskennzahlen** (Fälle, Durchlaufzeit, Varianten — mit Interpretation)
3. **Engpässe & Handlungsempfehlungen** (konkret pro Aktivität)
4. **Prozessstruktur** (Abhängigkeiten, Schleifen — was ist auffällig?)
5. **BI-Kennzahlen** (Volumen, Summen — was fällt auf?)
6. **Datenqualität** (Risiken für die Aussagekraft)

Verwende die genauen Zahlen oben. Keine neuen Zahlen erfinden. Zitiere Aktivitätsnamen
wörtlich.

{directive}
"""
    return prompt
