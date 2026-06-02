"""
Build an LLM prompt (German, markdown-oriented) from a report bundle.

Deliberately keeps numbers compact and truncates long lists so the full prompt
fits into the context window even for wide schemas.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.analytics.business_context import (
    activity_glossary_for,
    activity_meanings_for,
    bi_anchor_snippet,
    business_context_for,
    happy_path_for,
)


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


def _lookup_meaning(activity: str, meanings: Dict[str, str]) -> str:
    """Return the short business meaning for an activity name.
    Falls back to prefix matching for dynamic 'Typ: X → Y' activities."""
    if activity in meanings:
        return meanings[activity]
    if activity.startswith("Typ: ") or activity.startswith("Typ gesetzt: "):
        return "Auftragstyp-Änderung (z.B. Angebot → Auftrag)"
    return ""


def _classify_variant(variant: List[str], happy_path: List[str]) -> str:
    """Classify a variant sequence relative to the expected happy path.

    Returns one of:
      Normalablauf  — follows the happy path (may have extra steps)
      Abkürzung     — skips two or more expected middle steps
      Rückläufer    — at least one backwards step (rework / reversal)
      Abbruch       — never reaches the final step(s) of the happy path
    """
    if not happy_path or not variant:
        return ""

    hp_index = {a: i for i, a in enumerate(happy_path)}

    # Rückläufer: any consecutive pair that both appear in the happy path
    # but move backwards in its order.
    for i in range(len(variant) - 1):
        curr, nxt = variant[i], variant[i + 1]
        if curr in hp_index and nxt in hp_index and hp_index[nxt] < hp_index[curr]:
            return "Rückläufer"

    # Abbruch: never reaches the last two steps of the happy path.
    # Using the last two (not just the last) so that near-complete variants
    # that stop one step short are not falsely labelled Abbruch.
    terminal_set = set(happy_path[max(0, len(happy_path) - 2):])
    if not any(a in terminal_set for a in variant):
        return "Abbruch"

    # Abkürzung: skips two or more expected middle steps
    middle = happy_path[1:-1]
    skipped = sum(1 for step in middle if step not in variant)
    if skipped >= 2:
        return "Abkürzung"

    return "Normalablauf"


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


# ── Simple-mode section formatters ────────────────────────────────────────────
# These mirror the technical formatters above but strip jargon ("Schwelle",
# "Impact", "Stärke") that means nothing to a non-PM audience. Kept separate
# from the detailed formatters so the existing detailed report is untouched.

def _simple_bottleneck_section(
    bn: Dict[str, Any],
    meanings: Optional[Dict[str, str]] = None,
) -> str:
    by_act = _top(bn.get("by_activity", []), 5)
    rows = []
    for b in by_act:
        activity = b["activity"]
        meaning = _lookup_meaning(activity, meanings) if meanings else ""
        meaning_str = f" *({meaning})*" if meaning else ""
        rows.append(
            f"**{activity}**{meaning_str} — "
            f"Ø {b['avg_waiting_days']} Tage Wartezeit, {b['frequency']}× betroffen"
        )
    return _bullets(rows)


def _simple_connections_section(conn: Dict[str, Any]) -> str:
    strong = _top(conn.get("strong", []), 3)
    rows = [f"{c['from']} → {c['to']}" for c in strong]
    return _bullets(rows)


def _simple_loops_section(loops: List[Dict[str, Any]]) -> str:
    return _bullets([f"{lp.get('activity')}" for lp in _top(loops, 5)])


def _enriched_variants_section(
    var: Dict[str, Any],
    happy_path: Optional[List[str]] = None,
) -> str:
    """Variant list with classification tags when a happy path is declared."""
    top_vars = _top(var.get("top_variants", []), 5)
    rows = []
    for v in top_vars:
        seq = v["variant"]
        tag = _classify_variant(seq, happy_path) if happy_path else ""
        tag_str = f" **[{tag}]**" if tag else ""
        rows.append(f"{v['count']}×{tag_str} — {' → '.join(seq)}")
    return _bullets(rows)


_SEVERE_NULL_RATIO = 0.20  # >20% missing timestamps → worth flagging


def _has_severe_dq(dq: Dict[str, Any]) -> bool:
    """Return True only when data-quality issues are bad enough that a
    non-technical reader should be warned. Anything below threshold is noise
    and gets hidden from the simple report."""
    for s in dq.get("sources", []) or []:
        if (s.get("null_timestamp_ratio") or 0) > _SEVERE_NULL_RATIO:
            return True
    return False


def _simple_dq_warning(dq: Dict[str, Any]) -> str:
    sources = dq.get("sources", []) or []
    worst = max(
        sources,
        key=lambda s: s.get("null_timestamp_ratio") or 0,
        default=None,
    )
    if not worst:
        return ""
    pct = (worst.get("null_timestamp_ratio") or 0) * 100
    return (
        f"Hinweis: Die Quelle `{worst.get('table')}.{worst.get('timestamp_column')}` "
        f"hat {_fmt_num(pct, 1)}% fehlende Zeitstempel — einige Zahlen können "
        f"dadurch leicht ungenau sein."
    )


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


def _build_simple_pm_prompt(bundle: Dict[str, Any], lang: str) -> str:
    """Plain-language PM report aimed at SME craftsmen owners and managers.

    Differs from the detailed report in three ways:
      1. Consultant persona (not "Prozessanalyst").
      2. Section structure is action-oriented: what's good, where loss
         happens, what to do this week.
      3. Glossary embedded so the model translates PM jargon on the fly.
    """
    directive = _language_directive(lang)
    lang_label = "English" if lang == "en" else "Deutsch"

    persp = bundle.get("perspective", {})
    ov = bundle.get("overview", {})
    ck = bundle.get("case_kpis", {})

    overview = (
        f"- Prozess: **{persp.get('label') or persp.get('perspective_id')}**\n"
        f"- Vorgänge insgesamt: **{ov.get('total_cases', 0):,}**\n"
        f"- Ereignisse insgesamt: **{ov.get('total_events', 0):,}**\n"
        f"- Aktivitätsarten: {ov.get('n_activities', 0)} | "
        f"Verschiedene Abläufe: {ov.get('n_variants', 0)}\n"
        f"- Typische Vorgangsdauer: {_fmt_num(ck.get('median_case_duration_days'))} Tage "
        f"(in 95% der Fälle höchstens {_fmt_num(ck.get('p95_case_duration_days'))} Tage)"
    )

    pid = persp.get("perspective_id")

    dq_block = ""
    if _has_severe_dq(bundle.get("data_quality", {})):
        dq_block = "# Datenqualität\n" + _simple_dq_warning(bundle.get("data_quality", {}))

    biz_ctx = business_context_for(pid, persp.get("process_type"))
    biz_block = f"# Geschäftlicher Kontext\n{biz_ctx}" if biz_ctx else ""

    volume_snippet = bi_anchor_snippet(bundle)
    volume_block = (
        "# Geschäftliches Volumen (für Impact-Schätzung)\n"
        "Die folgenden Beträge sind die in den beteiligten Tabellen aggregierten "
        "Summen. Nutze sie, wenn du in den Empfehlungen eine konkrete Euro-Wirkung "
        "schätzt (z.B. 'verzögert ca. X € Working Capital um N Tage').\n"
        f"{volume_snippet}"
    ) if volume_snippet else ""

    # ── Activity glossary + happy-path classification (order perspectives only) ──
    glossary_text = activity_glossary_for(pid)
    glossary_block = (
        "# Was bedeuten die Aktivitäten\n"
        "Verwende diese Bedeutungen, wenn du Wartepunkte und Abläufe erklärst — "
        "nenne nie nur den Aktivitätsnamen, sondern immer auch was er im Betrieb bedeutet.\n"
        f"{glossary_text}"
    ) if glossary_text else ""

    meanings = activity_meanings_for(pid)
    happy_path = happy_path_for(pid)

    prompt = f"""{directive}

Du bist erfahrener Unternehmensberater für Handwerks- und Mittelstandsbetriebe.
Schreibe einen Bericht auf {lang_label} (Markdown), der dem Inhaber oder
Geschäftsführer in 2 Minuten klarmacht, was im Prozess passiert, wo Geld
oder Zeit verloren geht und was er konkret diese Woche tun sollte.

{biz_block}

{glossary_block}

Sprache & Stil:
- Keine Fachbegriffe aus Prozessmining oder Statistik im Fließtext.
- Wenn etwas Technisches erklärt werden muss, übersetze es ins Alltagsdeutsch.
- Übersetzungs-Glossar (verwende immer die rechte Spalte, nie die linke):
    Bottleneck / Engpass     → Wartepunkt, Stockung im Ablauf
    Variante                 → tatsächlicher Ablauf eines Vorgangs
    Loop / Schleife          → Wiederholung oder Nachbesserung
    Heuristics Net           → (gar nicht erwähnen)
    Throughput / Durchsatz   → Bearbeitungstempo
    Median                   → typischer Wert
    P95 / 95. Perzentil      → "in 95% der Fälle höchstens"
- Wenn du einen Aktivitätsnamen nennst, erkläre in einem Halbsatz, was er bedeutet
  (Hilfe dazu im Abschnitt "Was bedeuten die Aktivitäten" oben).
- Nur Zahlen aus den Daten unten verwenden, nichts erfinden oder schätzen.
- Konkrete Euro-Beträge nur nennen, wenn sie aus dem Abschnitt "Geschäftliches
  Volumen" plausibel ableitbar sind (z.B. anteilig nach Wartetagen oder
  Häufigkeit). Ist keine plausible Schätzung möglich, beschreibe die Wirkung
  in Worten statt eine Zahl zu erfinden.
- Empfehlungen sind nur dann nützlich, wenn sie eine handelnde Rolle nennen
  (Inhaber, Buchhaltung, Polier, Einkauf, Vertrieb) und einen klaren ersten Schritt.

Verfügbare Daten:

# Überblick
{overview}

# Wartepunkte im Ablauf (häufigste & längste)
{_simple_bottleneck_section(bundle.get("bottlenecks", {}), meanings or None)}

# Häufigste tatsächliche Abläufe
Legende: [Normalablauf] = Standardweg | [Abkürzung] = Schritte übersprungen |
[Rückläufer] = Schritt rückgängig gemacht | [Abbruch] = nie abgerechnet
{_enriched_variants_section(bundle.get("variants", {}), happy_path or None)}

# Typische Übergänge
{_simple_connections_section(bundle.get("connections", {}))}

# Wiederholungen / Nachbesserungen
{_simple_loops_section(bundle.get("loops", []))}

{volume_block}

{dq_block}

---
Struktur des Berichts. Beginne mit dem folgenden Titel als allererster Zeile,
dann genau diese Überschriften in dieser Reihenfolge:

# {persp.get('label') or persp.get('perspective_id')}

# Auf einen Blick
Zwei bis drei Sätze: Was sagt diese Auswertung dem Inhaber? Ist der Prozess
gesund, oder gibt es einen klaren Hebel? Eine konkrete Zahl als Anker.

# Was läuft gut
Drei Stichpunkte. Beziehe dich auf konkrete Aktivitäten oder Abläufe aus den
Daten oben. Nüchtern, aber motivierend.

# Wo Sie Zeit oder Geld verlieren
Drei Stichpunkte, jeweils mit:
- der konkreten Aktivität oder dem Wartepunkt (Name aus den Daten),
- der Dauer oder Häufigkeit aus den Daten,
- einer Einschätzung der Geschäftswirkung. Wenn der Abschnitt "Geschäftliches
  Volumen" Beträge enthält, leite einen konkreten Euro-Effekt ab
  (z.B. "blockiert ca. X € Working Capital für Ø Y Tage"). Liegen keine
  passenden Volumenzahlen vor, beschreibe die Wirkung in Worten oder Tagen
  ("verzögert den Zahlungseingang um durchschnittlich X Tage").

# Was Sie diese Woche tun sollten
Genau drei Aktionen, priorisiert. Jede Aktion in folgendem Format:
**1. [Aktion]** — *Verantwortlich: [Rolle]*
Erster Schritt: ein konkreter Satz, was als nächstes passieren muss.

# Wichtige Zahlen im Kontext
Vier bis sechs Kernzahlen aus den Daten oben, jeweils mit einer Halbzeile
Interpretation (gut / neutral / kritisch — in Worten, nicht als Symbol).

{directive}
"""
    return prompt


def build_report_prompt(
    bundle: Dict[str, Any],
    language: str = "de",
    mode: str | None = None,
) -> str:
    """Build the PM-report LLM prompt.

    mode:
      "simple"   → plain-language consultant report for non-technical owners.
      otherwise  → detailed analyst report (legacy default — unchanged).
    """
    lang = "en" if (language or "de").lower().startswith("en") else "de"

    if (mode or "").lower() == "simple":
        return _build_simple_pm_prompt(bundle, lang)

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

    pid = persp.get("perspective_id")
    lang_label = "English" if lang == "en" else "Deutsch"

    glossary_text = activity_glossary_for(pid)
    glossary_block = (
        "# Aktivitäten-Bedeutung\n"
        f"{glossary_text}"
    ) if glossary_text else ""

    meanings = activity_meanings_for(pid)
    happy_path = happy_path_for(pid)

    prompt = f"""{directive}

Du bist Prozessanalyst. Erstelle einen klaren, strukturierten Management-Bericht
auf {lang_label} (Markdown) basierend auf den folgenden Prozessmining-Metriken.
Schreibe nüchtern, konkret, ohne Floskeln. Priorisiere: (1) Engpässe und ihre
Geschäftswirkung, (2) auffällige Varianten/Schleifen, (3) Datenqualität.
Wenn du einen Aktivitätsnamen nennst, erkläre kurz was er im Betrieb bedeutet
(Hilfe dazu im Abschnitt "Aktivitäten-Bedeutung").

{glossary_block}

# Übersicht
{overview}

# Top-Engpässe (nach Impact)
{_bottleneck_section(bundle.get("bottlenecks", {}))}

# Häufigste Varianten
Legende: [Normalablauf] | [Abkürzung] = Schritte übersprungen |
[Rückläufer] = Schritt rückgängig gemacht | [Abbruch] = nie abgerechnet
{_enriched_variants_section(bundle.get("variants", {}), happy_path or None)}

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
3. **Engpässe & Handlungsempfehlungen** (konkret pro Aktivität, mit Erklärung was die Aktivität bedeutet)
4. **Prozessstruktur** (Abhängigkeiten, Schleifen — was ist auffällig?)
5. **Datenqualität** (Risiken für die Aussagekraft)

Verwende die genauen Zahlen oben. Keine neuen Zahlen erfinden. Zitiere Aktivitätsnamen
wörtlich, aber erkläre immer was sie bedeuten.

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


# ─────────────────────────────────────────────────────────────────────────────
# Ahrenfeld BI report prompt
# ─────────────────────────────────────────────────────────────────────────────
def build_Ahrenfeld_bi_report_prompt(
    bi_data: Dict[str, Any],
    language: str = "de",
    bi_sub_tab: int = -1,
) -> str:
    """Build an LLM prompt for the Ahrenfeld BI-focused report.

    bi_data keys (each is the raw list returned by the Ahrenfeld backend):
      finance:   { invoices, labour, liabilities }
      clients:   { clients, orders, projects }
      coworkers: { planning, time }
      materials: { monthly, top, by_type, stock }
    bi_sub_tab: which Ahrenfeld BI sub-tab is active
        -1 = all, 0 = Finance, 1 = Clients & Projects, 2 = Coworkers, 3 = Materials
    """
    lang = "en" if (language or "de").lower().startswith("en") else "de"
    directive = _language_directive(lang)
    lang_label = "English" if lang == "en" else "Deutsch"

    finance   = bi_data.get("finance", {})   or {}
    clients   = bi_data.get("clients", {})   or {}
    coworkers = bi_data.get("coworkers", {}) or {}
    materials = bi_data.get("materials", {}) or {}

    sections: List[str] = []

    # ── Finance & Liquidity ──────────────────────────────────────────────────
    if bi_sub_tab in (-1, 0):
        invoices    = finance.get("invoices", [])    or []
        labour      = finance.get("labour", [])      or []
        liabilities = finance.get("liabilities", []) or []

        total_gross = sum(_num(r.get("total_gross"))     for r in invoices)
        total_paid  = sum(_num(r.get("paid_sum"))        for r in invoices)
        total_out   = sum(_num(r.get("outstanding_sum")) for r in invoices)
        out_pct     = (total_out / total_gross * 100) if total_gross else 0.0
        n_invoices  = sum(int(r.get("invoice_count") or 0) for r in invoices)

        status_counts: Dict[str, int] = {}
        for r in invoices:
            s = str(r.get("status", "?"))
            status_counts[s] = status_counts.get(s, 0) + int(r.get("invoice_count") or 0)
        overdue_rows = [r for r in invoices if str(r.get("status")) == "OVERDUE"]
        avg_overdue = (
            sum(_num(r.get("avg_days_overdue")) for r in overdue_rows) / len(overdue_rows)
            if overdue_rows else 0
        )

        labour_total = sum(_num(r.get("total_timecost")) for r in labour)
        labour_hours = sum(_num(r.get("total_hours"))    for r in labour)
        cost_per_hr  = (labour_total / labour_hours) if labour_hours else 0

        supplier_gross = sum(_num(r.get("total_gross"))     for r in liabilities)
        supplier_paid  = sum(_num(r.get("paid_sum"))        for r in liabilities)
        supplier_out   = sum(_num(r.get("outstanding_sum")) for r in liabilities)
        # Top 3 cost-center IDs (names are empty in the source DB; we use the IDs)
        cc_map: Dict[Any, float] = {}
        for r in liabilities:
            cid = r.get("cost_center_id")
            if cid is None:
                continue
            cc_map[cid] = cc_map.get(cid, 0.0) + _num(r.get("total_gross"))
        top_cc = sorted(cc_map.items(), key=lambda kv: kv[1], reverse=True)[:3]

        fin_lines = [
            f"Kundenrechnungen — Brutto gesamt: **{_fmt_num(total_gross)} €**, bezahlt **{_fmt_num(total_paid)} €**, offen **{_fmt_num(total_out)} €** ({_fmt_num(out_pct, 1)}%)",
            f"Rechnungen gesamt: **{n_invoices}**, Status-Verteilung: " + (", ".join(f"{k}={v}" for k, v in status_counts.items()) or "—"),
            f"Überfällige Rechnungen Ø Verzug: **{_fmt_num(avg_overdue, 1)} Tage**",
            f"Lohnkosten (Cost Center Results): **{_fmt_num(labour_total)} €** über {_fmt_num(labour_hours)} h (Ø **{_fmt_num(cost_per_hr, 2)} €/h**)",
            f"Lieferanten-Rechnungen — Brutto **{_fmt_num(supplier_gross)} €**, bezahlt **{_fmt_num(supplier_paid)} €**, offen **{_fmt_num(supplier_out)} €**",
        ] + [
            f"Top-Kostenstelle CC #{cid}: **{_fmt_num(amt)} €** Lieferantenvolumen"
            for cid, amt in top_cc
        ]
        sections.append("# Finance & Liquidity\n" + _bullets(fin_lines))

    # ── Clients & Projects ───────────────────────────────────────────────────
    if bi_sub_tab in (-1, 1):
        client_list = clients.get("clients", [])  or []
        order_list  = clients.get("orders", [])   or []
        project_list = clients.get("projects", []) or []

        total_clients   = len(client_list)
        active_clients  = sum(1 for c in client_list if int(c.get("order_count") or 0) > 0)
        total_invoiced  = sum(_num(c.get("total_invoiced_gross")) for c in client_list)
        avg_per_active  = (total_invoiced / active_clients) if active_clients else 0
        n_orders   = len(order_list)
        n_projects = len(project_list)

        countries: Dict[str, int] = {}
        for c in client_list:
            cn = (c.get("country_name") or "").strip() or "Unbekannt"
            countries[cn] = countries.get(cn, 0) + 1
        top_country = max(countries, key=lambda k: countries[k]) if countries else "—"

        # Top 3 customers by invoiced_gross
        top_customers = sorted(
            client_list,
            key=lambda c: _num(c.get("total_invoiced_gross")),
            reverse=True,
        )[:3]

        # Order status mix (top 5)
        ord_status: Dict[str, int] = {}
        for o in order_list:
            s = (o.get("order_status") or "—").strip() or "—"
            ord_status[s] = ord_status.get(s, 0) + 1
        top_ord_status = sorted(ord_status.items(), key=lambda kv: kv[1], reverse=True)[:5]

        cli_lines = [
            f"Kunden gesamt: **{total_clients}**, aktiv (mit Aufträgen): **{active_clients}**",
            f"Gesamt fakturiert (brutto): **{_fmt_num(total_invoiced)} €**, Ø **{_fmt_num(avg_per_active)} €** pro aktivem Kunden",
            f"Aufträge gesamt: **{n_orders}**, Projekte gesamt: **{n_projects}**",
            f"Stärkstes Land: **{top_country}** ({countries.get(top_country, 0)} Kunden, {len(countries)} Länder insgesamt)",
        ] + [
            f"Top-Kunde **{(c.get('customer_name') or '?').strip()}** ({(c.get('country_name') or '—').strip()}): {_fmt_num(_num(c.get('total_invoiced_gross')))} € brutto, {int(c.get('order_count') or 0)} Aufträge"
            for c in top_customers
        ] + [
            f"Auftrags-Status '{s}': **{n}** Aufträge"
            for s, n in top_ord_status
        ]
        sections.append("# Clients & Projects\n" + _bullets(cli_lines))

    # ── Coworkers & Resources ────────────────────────────────────────────────
    if bi_sub_tab in (-1, 2):
        planning = coworkers.get("planning", []) or []
        time_agg = coworkers.get("time", [])     or []

        max_team       = max((int(p.get("team_size") or 0) for p in planning), default=0)
        total_planned  = sum(_num(p.get("planned_hours"))   for p in planning)
        total_contgnt  = sum(_num(p.get("contingent_hours")) for p in planning)
        utilization    = (total_planned / total_contgnt * 100) if total_contgnt else 0

        total_labour   = sum(_num(t.get("total_labour_cost")) for t in time_agg)
        # Avg employees per active month
        months = set((t.get("year"), t.get("month")) for t in time_agg if t.get("year") and t.get("month"))
        sum_emp        = sum(int(t.get("employee_count") or 0) for t in time_agg)
        avg_emp_month  = (sum_emp / len(months)) if months else 0

        # Top 3 cost centers by labour cost (IDs since names empty)
        cc_map: Dict[Any, float] = {}
        for t in time_agg:
            cid = t.get("cost_center_id")
            if cid is None:
                continue
            cc_map[cid] = cc_map.get(cid, 0.0) + _num(t.get("total_labour_cost"))
        top_cc = sorted(cc_map.items(), key=lambda kv: kv[1], reverse=True)[:3]

        cw_lines = [
            f"Maximale Teamgröße (Woche): **{max_team}** Mitarbeitende",
            f"Geplante Stunden gesamt: **{_fmt_num(total_planned)} h**, Kapazität (Kontingent): **{_fmt_num(total_contgnt)} h**, Auslastung: **{_fmt_num(utilization, 1)}%**",
            f"Lohnkosten (Zeiterfassungen): **{_fmt_num(total_labour)} €**",
            f"Ø Mitarbeiter-Einträge pro Monat: **{_fmt_num(avg_emp_month, 1)}** über {len(months)} Monate",
            f"Planungswochen erfasst: **{len(planning)}**, Zeiterfassungs-Aggregate: **{len(time_agg)}**",
        ] + [
            f"Top-Kostenstelle CC #{cid}: **{_fmt_num(amt)} €** Lohnkosten"
            for cid, amt in top_cc
        ]
        sections.append("# Coworkers & Resources\n" + _bullets(cw_lines))

    # ── Materials ────────────────────────────────────────────────────────────
    if bi_sub_tab in (-1, 3):
        monthly  = materials.get("monthly", [])  or []
        top_mats = materials.get("top", [])      or []
        by_type  = materials.get("by_type", [])  or []
        stock    = materials.get("stock", [])    or []

        total_spend = sum(_num(m.get("total_cost")) for m in monthly)
        n_events    = sum(int(m.get("usage_events") or 0) for m in monthly)
        n_types     = len({t.get("material_type") for t in by_type if t.get("material_type")})
        in_stock    = sum(1 for s in stock if _num(s.get("stock_quantity")) > 0)

        type_spend = sorted(
            [(t.get("material_type") or "?", _num(t.get("total_cost"))) for t in by_type],
            key=lambda kv: kv[1], reverse=True,
        )[:5]
        top3_mats = sorted(top_mats, key=lambda m: _num(m.get("total_cost")), reverse=True)[:3]

        mat_lines = [
            f"Materialeinsatz gesamt: **{_fmt_num(total_spend)} €** über **{n_events}** Vorgänge",
            f"Material-Typen erfasst: **{n_types}**, lagernde Positionen: **{in_stock}**",
        ] + [
            f"Typ '{t}': **{_fmt_num(v)} €** Materialeinsatz"
            for t, v in type_spend if t
        ] + [
            f"Top-Material '{(m.get('material_name') or '?').strip()}' ({m.get('material_type') or '?'}): {_fmt_num(_num(m.get('total_cost')))} € über {int(m.get('usage_count') or 0)} Verwendungen"
            for m in top3_mats
        ]
        sections.append("# Materials\n" + _bullets(mat_lines))

    combined = "\n\n".join(sections) if sections else "- (Keine BI-Daten verfügbar)"

    tab_names = ["Finance & Liquidity", "Clients & Projects", "Coworkers & Resources", "Materials"]
    active_tab_note = (
        f"Aktiver Tab: **{tab_names[bi_sub_tab]}**" if 0 <= bi_sub_tab < len(tab_names)
        else "Alle Ahrenfeld BI-Tabs"
    )

    prompt = f"""{directive}

Du bist Business-Analyst für Ahrenfeld (Bauunternehmen, Firebird-ERP). Erstelle einen
klaren, strukturierten BI-Bericht auf {lang_label} (Markdown) basierend auf den folgenden
Kennzahlen. {active_tab_note}. Schreibe nüchtern, konkret, ohne Floskeln.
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
