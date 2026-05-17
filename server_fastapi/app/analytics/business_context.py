"""Per-perspective business framing for the simple-mode PM report.

Each entry tells the model *what this process means for the business*, *why
delays here matter*, and *what a concrete recommendation looks like for this
process*. Without this, the LLM produces generic structure-of-the-graph
recommendations ("activity X is a bottleneck") instead of business actions
("Bitten Sie die Buchhaltung, die 14 OPEN-Rechnungen freizugeben").

The strings are written in the same voice the report should adopt: nüchtern,
konkret, role-named, with action verbs.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


# Per-perspective framing. Keys cover both K&S (pm_*) and Ahrenfeld (pm_gb_*)
# registries. Unknown perspective_ids fall back to a process_type-keyed default
# in business_context_for().
_BUSINESS_CONTEXTS: Dict[str, str] = {
    # ── K&S (Postgres) ───────────────────────────────────────────────────────
    "pm_ar_invoice": (
        "Diese Auswertung betrifft Ihren Zahlungseingang und Cashflow. "
        "Wartepunkte verzögern Geldeingänge und binden Working Capital — "
        "jeder Tag Verzug ist Kapital, das nicht für Material oder Löhne "
        "verfügbar ist. "
        "Gute Empfehlungen nennen Rolle und ersten Schritt, z.B.: "
        "'Buchhaltung prüft die N Rechnungen im Status OPEN > 14 Tage'; "
        "'Vereinfachen Sie Vorlage X, die wiederholt korrigiert werden muss'; "
        "'Automatische Erinnerung für Schritt Y aufsetzen'."
    ),
    "pm_supplier_payment": (
        "Diese Auswertung betrifft Ihre Lieferantendisziplin und Skonto-Quote. "
        "Spät bezahlte Lieferanten kosten Vertrauen; verpasste Skonto-Fristen "
        "kosten direkt 2–3% des Rechnungsbetrags. "
        "Gute Empfehlungen z.B.: 'Buchhaltung priorisiert die in Skonto-Frist "
        "offenen Rechnungen'; 'Klären Sie mit Lieferant X den wiederkehrenden "
        "Freigabe-Stau'."
    ),
    "pm_project_delivery": (
        "Diese Auswertung betrifft Ihre Termintreue und die Abwicklung auf "
        "der Baustelle. Lange Wartepunkte zwischen Planung und Ausführung "
        "verzögern die Fakturierung und verärgern Kunden. "
        "Gute Empfehlungen z.B.: 'Klären Sie mit dem Polier, warum "
        "Aktivität X im Schnitt N Tage offen bleibt'; 'Prüfen Sie, ob für "
        "Übergabeschritt Y eine Checkliste fehlt'."
    ),
    "pm_quote_to_order": (
        "Diese Auswertung betrifft Ihre Vertriebsleistung — wie viele "
        "Angebote zu Aufträgen werden und wie schnell. Lange Wartepunkte "
        "im Angebotsprozess kosten Abschlüsse; nicht umgewandelte Angebote "
        "sind verlorenes Geschäft. "
        "Gute Empfehlungen z.B.: 'Vertrieb fasst alle Angebote älter als "
        "N Tage aktiv nach'; 'Vereinfachen Sie Schritt Y, wenn er wiederholt "
        "zu Verzögerung führt'."
    ),
    "pm_staged_billing": (
        "Diese Auswertung betrifft Ihren VOB-Rechnungslauf — "
        "Abschlagszahlungen während des Projekts und die Schlussrechnung. "
        "Verzögerte Abschläge binden Liquidität über Monate; offene "
        "Schlussrechnungen verschleppen den Projektabschluss. "
        "Gute Empfehlungen z.B.: 'Buchhaltung prüft alle Projekte mit "
        "ausstehender Schlussrechnung > 30 Tage'; 'Feste Kadenz für "
        "Abschlagsrechnungen je Projektphase einführen'."
    ),
    "pm_workforce": (
        "Diese Auswertung betrifft Ihre Personalauslastung — Geplant vs "
        "Tatsächlich. Lücken zwischen Planung und Ist bedeuten entweder "
        "schlechte Planung oder verlorene Arbeitszeit; beides kostet Geld. "
        "Gute Empfehlungen z.B.: 'Polier klärt mit Mitarbeiter X die "
        "auffällig vielen unbestätigten Stunden'; 'Prüfen Sie, ob für "
        "Aufgabe Y die Planung systematisch zu kurz angesetzt ist'."
    ),
    "pm_procurement": (
        "Diese Auswertung betrifft Ihren Wareneingang und die "
        "Lieferantenzuverlässigkeit. Verspätete oder fehlende Wareneingänge "
        "verzögern Baustellen und blockieren laufende Aufträge. "
        "Gute Empfehlungen z.B.: 'Einkauf spricht mit Lieferant X über "
        "wiederkehrende Verspätungen bei Artikel Y'; 'Prüfen Sie, ob ein "
        "Zweitlieferant für Artikel Z sinnvoll ist'."
    ),

    # ── Ahrenfeld (Firebird) ─────────────────────────────────────────────────
    "pm_gb_order_lifecycle": (
        "Diese Auswertung betrifft Ihren Auftragsdurchlauf — vom Erstkontakt "
        "bis zur Ablage. Aufträge, die in einem Zwischenstatus stecken, "
        "binden Aufmerksamkeit und verzögern die Fakturierung. "
        "Gute Empfehlungen z.B.: 'Vertrieb prüft alle Aufträge im Status X "
        "älter als N Tage'; 'Klären Sie, warum der Übergang Y → Z "
        "systematisch zu lange dauert'."
    ),
    "pm_gb_ar_invoice": (
        "Diese Auswertung betrifft Ihren Zahlungseingang und das Mahnwesen. "
        "Wartepunkte im Rechnungslauf binden Liquidität; eine hohe "
        "Mahnstufe deutet auf Kunden mit Zahlungsproblemen oder unklaren "
        "Rechnungen hin. "
        "Gute Empfehlungen z.B.: 'Buchhaltung geht alle Rechnungen in "
        "Mahnstufe ≥ 2 mit dem Vertrieb durch'; 'Identifizieren Sie Kunden "
        "mit wiederkehrenden Skonto-Versäumnissen'."
    ),
    "pm_gb_ap_invoice": (
        "Diese Auswertung betrifft Ihre Lieferantendisziplin und "
        "Skonto-Quote. Verpasste Skonto-Fristen kosten direkt 2–3% des "
        "Rechnungsbetrags; spät bezahlte Lieferanten kosten Vertrauen. "
        "Gute Empfehlungen z.B.: 'Buchhaltung priorisiert die in "
        "Skonto-Frist offenen Rechnungen'; 'Klären Sie mit Lieferant X "
        "den wiederkehrenden Freigabe-Stau'."
    ),
    "pm_gb_procurement": (
        "Diese Auswertung betrifft Ihre Beschaffungskette — von der "
        "Bestellung über den Wareneingang bis zur Lieferantenzahlung. "
        "Verzögerungen zwischen Bestellung und Wareneingang blockieren "
        "Baustellen; Diskrepanzen zwischen Wunsch- und Liefertermin zeigen "
        "Lieferantenrisiken. "
        "Gute Empfehlungen z.B.: 'Einkauf spricht mit Lieferant X über "
        "regelmäßige Verzüge bei Artikel Y'; 'Prüfen Sie Zweitlieferanten "
        "für kritische Artikel'."
    ),
    "pm_gb_workforce": (
        "Diese Auswertung betrifft Ihre tägliche Personaleinsatz-Disziplin "
        "— Schichten, Tätigkeitswechsel, ungebuchte Zeiten. "
        "Auffällige Muster (häufige Wechsel, lange Pausen, fehlende "
        "Schichtenden) zeigen, wo Zeit verloren geht oder Dokumentation "
        "lückenhaft ist. "
        "Gute Empfehlungen z.B.: 'Polier klärt mit Mitarbeiter X die "
        "auffälligen Unterbrechungen'; 'Setzen Sie eine feste Abmelde-"
        "Routine für Schichtende auf'."
    ),
    "pm_gb_field_craftsman": (
        "Diese Auswertung betrifft die tatsächliche Arbeit auf der "
        "Baustelle — was wird gemacht, was wird übersprungen. "
        "Häufige 'Skipped'-Aktivitäten oder Abweichungen zum "
        "Backoffice-Status zeigen, wo Dokumentationspflichten nicht "
        "eingehalten werden oder Prozesse in der Praxis nicht funktionieren. "
        "Gute Empfehlungen z.B.: 'Polier klärt, warum Aktivität X in N "
        "Aufträgen übersprungen wird'; 'Vereinfachen Sie das mobile "
        "Formular, wenn Mitarbeiter es wiederholt umgehen'."
    ),
    "pm_gb_delivery_billing": (
        "Diese Auswertung betrifft Ihre Umsatz-Pipeline — von der Lieferung "
        "über die Rechnung bis zur Zahlung. Wartepunkte zwischen Lieferschein "
        "und Rechnung verzögern Geldeingänge; Stornos oder Abschläge zeigen "
        "Disziplinlücken. "
        "Gute Empfehlungen z.B.: 'Klären Sie, warum Aufträge nach Lieferung "
        "N Tage bis zur Rechnung brauchen'; 'Reduzieren Sie Stornos durch "
        "klarere Vorab-Abstimmung mit dem Kunden'."
    ),
}


# Generic fallback if a perspective_id isn't in the explicit map but its
# process_type is known. Keeps custom user-defined perspectives useful.
_PROCESS_TYPE_FALLBACKS: Dict[str, str] = {
    "Financial": (
        "Diese Auswertung betrifft Ihre Zahlungsströme. Wartepunkte binden "
        "Liquidität oder verschieben Geldeingänge. Gute Empfehlungen nennen "
        "eine Rolle (Buchhaltung, Vertrieb) und einen konkreten ersten Schritt."
    ),
    "Operations": (
        "Diese Auswertung betrifft Ihre Auftragsabwicklung. Wartepunkte "
        "verzögern Lieferungen und kosten Termintreue. Gute Empfehlungen "
        "nennen eine Rolle (Polier, Projektleitung) und einen konkreten "
        "ersten Schritt."
    ),
    "Sales": (
        "Diese Auswertung betrifft Ihren Vertrieb. Lange Wartepunkte kosten "
        "Abschlüsse. Gute Empfehlungen nennen eine Rolle (Vertrieb, Inhaber) "
        "und einen konkreten ersten Schritt."
    ),
    "Supply Chain": (
        "Diese Auswertung betrifft Ihre Beschaffung und Lieferantendisziplin. "
        "Verzögerungen blockieren Baustellen oder Aufträge. Gute Empfehlungen "
        "nennen eine Rolle (Einkauf) und einen konkreten ersten Schritt."
    ),
    "HR / Operations": (
        "Diese Auswertung betrifft Ihre Personalauslastung. Lücken zwischen "
        "Planung und Ist kosten Geld. Gute Empfehlungen nennen eine Rolle "
        "(Polier, Schichtleitung) und einen konkreten ersten Schritt."
    ),
}


def business_context_for(
    perspective_id: Optional[str],
    process_type: Optional[str] = None,
) -> str:
    """Return the business-framing block for ``perspective_id``.

    Falls back to a ``process_type``-keyed generic block, then to "" if
    neither is recognised. The empty string is a deliberate signal for the
    prompt builder to skip the section entirely.
    """
    if perspective_id and perspective_id in _BUSINESS_CONTEXTS:
        return _BUSINESS_CONTEXTS[perspective_id]
    if process_type and process_type in _PROCESS_TYPE_FALLBACKS:
        return _PROCESS_TYPE_FALLBACKS[process_type]
    # Try the first word of process_type (e.g. "Sales / Financial" → "Sales")
    if process_type:
        head = process_type.split("/")[0].strip()
        if head in _PROCESS_TYPE_FALLBACKS:
            return _PROCESS_TYPE_FALLBACKS[head]
    return ""


def _fmt_eur(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "n/a"
    if abs(f) >= 1_000_000:
        return f"{f/1_000_000:.1f} Mio. €"
    if abs(f) >= 1000:
        return f"{f:,.0f} €"
    return f"{f:.2f} €"


def bi_anchor_snippet(bundle: Dict[str, Any], max_measures: int = 4) -> str:
    """Compact business-volume snippet for the prompt.

    Takes the top measures by absolute sum across ``bundle['bi']['per_table']``
    and renders them as bullets so the model has concrete € figures it can
    anchor financial-impact estimates to ("delays bind ~X € Working Capital"
    instead of "delays bind significant capital").

    Returns "" when BI data is absent or empty — caller should skip the
    section in that case.
    """
    bi = bundle.get("bi") or {}
    per_table = bi.get("per_table") or []
    if not per_table:
        return ""

    # Collect (table, label, sum) tuples, drop zero/None sums.
    measures: List[Dict[str, Any]] = []
    for t in per_table:
        if not isinstance(t, dict):
            continue
        table = t.get("table", "?")
        for m in t.get("measures", []) or []:
            if not isinstance(m, dict):
                continue
            s = m.get("sum")
            if s is None:
                continue
            try:
                if abs(float(s)) < 1:
                    continue
            except (TypeError, ValueError):
                continue
            measures.append({
                "table": table,
                "label": m.get("label") or m.get("column") or "?",
                "sum":   s,
            })

    if not measures:
        return ""

    measures.sort(key=lambda r: abs(float(r["sum"])), reverse=True)
    top = measures[:max_measures]
    rows = [
        f"- {m['label']} (`{m['table']}`): **{_fmt_eur(m['sum'])}**"
        for m in top
    ]
    return "\n".join(rows)
