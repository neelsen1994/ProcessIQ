"""
Build an LLM prompt (German, markdown-oriented) from a report bundle.

Deliberately keeps numbers compact and truncates long lists so the full prompt
fits into the context window even for wide schemas.
"""
from __future__ import annotations

from typing import Any, Dict, List


def _num(v: Any) -> float:
    """Coerce a BI value to float. The BI service returns some numeric columns
    (notably /material/projects) as strings, so summing them raw would crash."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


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
auf {lang_label} (Markdown) basierend auf den folgenden Prozessmining-Metriken.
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

# Datenqualität
{_dq_section(bundle.get("data_quality", {}))}

---
Struktur des Berichts:
1. **Executive Summary** (3–5 Sätze: Gesamtbild, größter Hebel)
2. **Prozesskennzahlen** (Fälle, Durchlaufzeit, Varianten — mit Interpretation)
3. **Engpässe & Handlungsempfehlungen** (konkret pro Aktivität)
4. **Prozessstruktur** (Abhängigkeiten, Schleifen — was ist auffällig?)
5. **Datenqualität** (Risiken für die Aussagekraft)

Verwende die genauen Zahlen oben. Keine neuen Zahlen erfinden. Zitiere Aktivitätsnamen
wörtlich.

{directive}
"""
    return prompt


def build_bi_report_prompt(bi_data: Dict[str, Any], language: str = "de", bi_sub_tab: int = -1) -> str:
    """Build an LLM prompt for the BI-focused report.

    bi_data keys: finance, clients, coworkers, material, sales
    bi_sub_tab: which sub-tab is active (-1 = all tabs)
    """
    lang = "en" if (language or "de").lower().startswith("en") else "de"
    directive = _language_directive(lang)
    lang_label = "English" if lang == "en" else "Deutsch"

    sections: List[str] = []

    finance = bi_data.get("finance", {})
    clients = bi_data.get("clients", {})
    coworkers = bi_data.get("coworkers", {})
    material = bi_data.get("material", {})
    sales = bi_data.get("sales", {})

    # Finance & Liquidity section
    if bi_sub_tab in (-1, 0):
        invoices = finance.get("invoices", [])
        salaries = finance.get("salaries", [])
        liabilities = finance.get("liabilities", [])

        open_statuses = {"OPEN", "DUE_SOON", "OVERDUE", "BLOCKED"}
        open_total = sum(r.get("total_sum", 0) or 0 for r in invoices if str(r.get("status", "")) in open_statuses)
        overdue_count = sum(r.get("count", 0) or 0 for r in invoices if str(r.get("status", "")) == "OVERDUE")
        overdue_rows = [r for r in invoices if str(r.get("status", "")) == "OVERDUE"]
        avg_delay = (
            sum(r.get("average_days_overdue", 0) or 0 for r in overdue_rows) / len(overdue_rows)
            if overdue_rows else 0
        )
        paid_total = sum(r.get("paid_sum", 0) or 0 for r in invoices)
        total_salary = sum(r.get("total_sum", 0) or 0 for r in salaries)
        total_liab = sum(r.get("total_sum", 0) or 0 for r in liabilities)
        status_counts: Dict[str, int] = {}
        for r in invoices:
            s = str(r.get("status", "?"))
            status_counts[s] = status_counts.get(s, 0) + (r.get("count", 0) or 0)

        fin_lines = [
            f"Offene Forderungen (OPEN/DUE_SOON/OVERDUE/BLOCKED): **{_fmt_num(open_total)} €**",
            f"Überfällige Rechnungen: **{overdue_count}** (Ø {_fmt_num(avg_delay, 1)} Tage Verzug)",
            f"Bezahlte Summe gesamt: **{_fmt_num(paid_total)} €**",
            f"Gehaltskosten gesamt: **{_fmt_num(total_salary)} €**",
            f"Verbindlichkeiten gesamt: **{_fmt_num(total_liab)} €**",
            f"Rechnungsstatus-Verteilung: " + ", ".join(f"{k}={v}" for k, v in status_counts.items()),
        ]
        sections.append("# Finance & Liquidity\n" + _bullets(fin_lines))

    # Clients & Projects section
    if bi_sub_tab in (-1, 1):
        client_list = clients.get("clients", [])
        total_clients = len(client_list)
        projects = [p for c in client_list for p in (c.get("projects") or [])]
        total_projects = len(projects)
        project_values = [p.get("total_cost", 0) or 0 for p in projects]
        avg_val = sum(project_values) / len(project_values) if project_values else 0
        big_threshold = avg_val * 2
        big_count = sum(1 for v in project_values if v >= big_threshold)
        regions: Dict[str, int] = {}
        for c in client_list:
            r = c.get("country") or c.get("city") or "?"
            regions[r] = regions.get(r, 0) + 1
        top_region = max(regions, key=lambda k: regions[k]) if regions else "—"
        recurring_count = sum(1 for c in client_list if len(c.get("projects") or []) > 1)

        cli_lines = [
            f"Kunden gesamt: **{total_clients}**",
            f"Stammkunden (>1 Projekt): **{recurring_count}**",
            f"Projekte gesamt: **{total_projects}**",
            f"Ø Projektvolumen (total_cost): **{_fmt_num(avg_val)} €**",
            f"Großprojekte (≥ 2× Durchschnitt): **{big_count}**",
            f"Stärkste Region: **{top_region}** ({regions.get(top_region, 0)} Kunden)",
        ]
        sections.append("# Clients & Projects\n" + _bullets(cli_lines))

    # Coworkers section
    if bi_sub_tab in (-1, 2):
        teams = coworkers.get("teams", [])
        total_rows = len(teams)
        if total_rows > 0:
            avg_perf = (sum(t.get("performance", 0) or 0 for t in teams) / total_rows) * 100
            nonprod_count = sum(1 for t in teams if t.get("status") == "NOT_PRODUCTIVE")
            nonprod_pct = (nonprod_count / total_rows) * 100
            sum_credit = sum(t.get("sum_credit", 0) or 0 for t in teams)
            sum_used = sum(t.get("sum_used_realtime", 0) or 0 for t in teams)
            util_pct = min(100.0, (sum_credit / sum_used) * 100) if sum_used > 0 else 0
            team_map: Dict[str, Any] = {}
            for row in teams:
                name = row.get("team_name") or "Unknown"
                if name not in team_map:
                    team_map[name] = {"sum_perf": 0.0, "cnt": 0}
                team_map[name]["sum_perf"] += row.get("performance", 0) or 0
                team_map[name]["cnt"] += 1
            top_teams_sorted = sorted(
                team_map.items(),
                key=lambda kv: kv[1]["sum_perf"] / kv[1]["cnt"] if kv[1]["cnt"] else 0,
                reverse=True,
            )[:3]
        else:
            avg_perf = nonprod_pct = util_pct = 0.0
            top_teams_sorted = []

        cw_lines = [
            f"Datensätze gesamt: **{total_rows}**",
            f"Ø Performance: **{_fmt_num(avg_perf, 1)}%**",
            f"Nicht-produktive Einträge: **{_fmt_num(nonprod_pct, 1)}%**",
            f"Auslastung (sum_credit / sum_used_realtime): **{_fmt_num(util_pct, 1)}%**",
        ] + [
            f"Team '{name}': Ø {_fmt_num((d['sum_perf'] / d['cnt']) * 100, 1)}% Performance"
            for name, d in top_teams_sorted if d["cnt"] > 0
        ]
        sections.append("# Coworkers\n" + _bullets(cw_lines))

    # Material section
    if bi_sub_tab in (-1, 3):
        mat_projects = material.get("projects", [])
        procurement = material.get("procurement", [])
        suppliers = material.get("suppliers", [])
        ratio_by_year = material.get("ratio_by_year", [])

        total_mat = sum(_num(r.get("material_cost")) for r in mat_projects)
        total_rev = sum(_num(r.get("total_revenue")) for r in mat_projects)
        valid_pct = [_num(r.get("material_pct")) for r in mat_projects if _num(r.get("total_revenue")) > 0]
        avg_ratio = sum(valid_pct) / len(valid_pct) if valid_pct else None
        top_sup = sorted(suppliers, key=lambda s: _num(s.get("total_invoiced")), reverse=True)[:3]
        total_procurement = sum(_num(r.get("total_amount")) for r in procurement)

        mat_lines = [
            f"Materialkosten gesamt: **{_fmt_num(total_mat)} €**",
            f"Umsatz (Projekte) gesamt: **{_fmt_num(total_rev)} €**",
            f"Ø Materialeinsatzquote: **{_fmt_num(avg_ratio, 1)}%**" if avg_ratio is not None else "Materialeinsatzquote: n/a",
            f"Beschaffungsvolumen gesamt: **{_fmt_num(total_procurement)} €**",
            f"Lieferanten: **{len(suppliers)}**",
        ] + [
            f"Top-Lieferant '{s.get('supplier_id', '?')}': {_fmt_num(_num(s.get('total_invoiced')))} € fakturiert"
            for s in top_sup
        ]
        sections.append("# Material\n" + _bullets(mat_lines))

    # Sales section
    if bi_sub_tab in (-1, 4):
        client_list_s = sales.get("clients", [])
        projects_s = [p for c in client_list_s for p in (c.get("projects") or [])]
        total_rev_s = sum(p.get("total_cost", 0) or 0 for p in projects_s)
        outstanding_s = sum(
            (p.get("total_cost", 0) or 0) - (p.get("total_paid", 0) or 0)
            for p in projects_s
        )
        recurring = sum(1 for c in client_list_s if len(c.get("projects") or []) > 1)
        new_clients = sum(1 for c in client_list_s if len(c.get("projects") or []) == 1)

        sal_lines = [
            f"Gesamtumsatz (total_cost): **{_fmt_num(total_rev_s)} €**",
            f"Offene Forderungen (total_cost − total_paid): **{_fmt_num(outstanding_s)} €**",
            f"Stammkunden (>1 Projekt): **{recurring}**",
            f"Neukunden (1 Projekt): **{new_clients}**",
        ]
        sections.append("# Sales\n" + _bullets(sal_lines))

    combined = "\n\n".join(sections) if sections else "- (Keine BI-Daten verfügbar)"

    tab_names = ["Finance & Liquidity", "Clients & Projects", "Coworkers", "Material", "Sales"]
    active_tab_note = (
        f"Aktiver Tab: **{tab_names[bi_sub_tab]}**" if 0 <= bi_sub_tab < len(tab_names)
        else "Alle BI-Tabs"
    )

    prompt = f"""{directive}

Du bist Business-Analyst. Erstelle einen klaren, strukturierten BI-Bericht
auf {lang_label} (Markdown) basierend auf den folgenden Kennzahlen.
{active_tab_note}. Schreibe nüchtern, konkret, ohne Floskeln.
Priorisiere: (1) finanzielle Risiken und Chancen, (2) operative Auffälligkeiten,
(3) konkrete Handlungsempfehlungen.

{combined}

---
Struktur des Berichts:
1. **Executive Summary** (3–5 Sätze: wichtigste Erkenntnisse, größte Risiken/Chancen)
2. **Kennzahlen-Analyse** (pro verfügbarem Bereich: Interpretation der Zahlen)
3. **Auffälligkeiten & Risiken** (was ist besorgniserregend oder positiv überraschend?)
4. **Handlungsempfehlungen** (konkret, priorisiert)

Verwende die genauen Zahlen oben. Keine neuen Zahlen erfinden.

{directive}
"""
    return prompt
