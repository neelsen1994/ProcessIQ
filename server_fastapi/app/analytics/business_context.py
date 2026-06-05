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
    "pm_gb_order_status": (
        "Diese Auswertung zeigt, wie Aufträge die Statusfolge durchlaufen — "
        "von der Planung über die Baustelle bis zur Ablage. "
        "Wartepunkte zwischen Status-Schritten zeigen, wo Aufträge feststecken. "
        "Besonders kritisch: jede Wartezeit bei 'Fertigungsstellungsanzeige' "
        "blockiert direkt die Rechnungsstellung. "
        "Gute Empfehlungen z.B.: 'Vertrieb prüft alle Aufträge im Status Planung "
        "älter als 14 Tage'; 'Klären Sie, warum Aufträge nach der "
        "Fertigungsstellungsanzeige nicht sofort abgerechnet werden'."
    ),
    "pm_gb_order_type": (
        "Diese Auswertung zeigt, wann und wie Auftragstypen vergeben und "
        "geändert werden — insbesondere die Konvertierung von Angeboten zu "
        "bestätigten Aufträgen, die den eigentlichen Verkaufsabschluss markiert. "
        "Lange Wartezeit bis zur ersten Typvergabe deutet auf Erfassungslücken; "
        "häufige Typ-Wechsel können auf unklare Auftragsstruktur hinweisen. "
        "Gute Empfehlungen z.B.: 'Vertrieb stellt sicher, dass neue Aufträge "
        "sofort mit dem richtigen Typ angelegt werden'; 'Klären Sie, welche "
        "Typ-Wechsel häufig vorkommen und ob sie vermeidbar sind'."
    ),
    "pm_gb_order_lifecycle": (
        "Diese Auswertung betrifft Ihren Auftragsdurchlauf — vom Erstkontakt "
        "bis zur Ablage, mit Status- und Typwechseln kombiniert. "
        "Aufträge, die in einem Zwischenstatus stecken, binden Aufmerksamkeit "
        "und verzögern die Fakturierung. "
        "Gute Empfehlungen z.B.: 'Vertrieb prüft alle Aufträge im Status Planung "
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
        "Diese Auswertung betrifft Ihre Beschaffungskette — von der Bestellung "
        "bis zur Lieferantenzahlung. Wichtig: nur 48% der Bestellungen haben eine "
        "verknüpfte Rechnung — bei den restlichen 52% fehlt entweder die Abrechnung "
        "oder die Bestellnummer auf der Lieferantenrechnung. Das ist die häufigste "
        "Lücke im Prozess. Außerdem erfassen nur 18% der Bestellungen einen "
        "Wunschliefertermin, was Lieferantenverzüge im System unsichtbar macht. "
        "Gute Empfehlungen z.B.: 'Einkauf stellt sicher, dass jede Bestellnummer "
        "auf der Lieferantenrechnung erscheint'; 'Wunschlieferdatum bei jeder "
        "Bestellung eintragen, um Verzüge messbar zu machen'."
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


# ── Activity glossaries (Ahrenfeld order perspectives only) ───────────────────
# Pre-formatted text blocks injected into the prompt so the LLM knows what
# each activity *means* in plain German, not just its technical name.

_ACTIVITY_GLOSSARIES: Dict[str, str] = {
    "pm_gb_field_craftsman": (
        "**Was dieser Graph zeigt:** Welche Dokumentengruppen ein Handwerker "
        "auf der Baustelle in welcher Reihenfolge am Mobilgerät geöffnet hat. "
        "Jeder Fall (Case) = ein Auftrag.\n"
        "\n"
        "**Wichtiger Hinweis zu Aktivitätsnamen:** Alle Aktivitäten enden auf "
        "'— Aufgerufen', weil die Felder CNL_TIMES_OK und CNL_TIMES_SKIPPED in dieser "
        "Datenbank durchgängig leer sind. Die eigentlich vorgesehenen Qualifikatoren "
        "('OK erfasst', 'Übersprungen', 'Gemischt') erscheinen im Graphen nicht. "
        "Der Graph zeigt daher nur Öffnungs-Muster, nicht ob etwas ausgefüllt wurde.\n"
        "\n"
        "**Häufigste Dokumentengruppen (= Aktivitäten im Graphen):**\n"
        "- **Fotomaterial — Aufgerufen** — Fotodokumentation geöffnet (38% aller Log-Einträge)\n"
        "- **C Leistungsnachweis Ablage — Aufgerufen** — Leistungsnachweis-Archiv geöffnet (36%)\n"
        "- **Dokument — Aufgerufen** — Dokument ohne zugewiesene Gruppe (13%)\n"
        "- **C Abnahmeschein — Aufgerufen** — Abnahme-/Unterschriftsdokument geöffnet (4%)\n"
        "- **Wartungslisten — Aufgerufen** — Wartungscheckliste geöffnet (3%)\n"
        "- **Grundrisse / Lagepläne — Aufgerufen** — Pläne auf Baustelle geöffnet (2%)\n"
        "- **C Grüne Karte — Aufgerufen** — regulatorisches Compliance-Dokument (1%)\n"
        "\n"
        "**Achtung bei Wartezeiten:** Einige wenige Aufträge haben über 100.000 "
        "Log-Einträge — wahrscheinlich Daueraufträge/Wartungsverträge. Diese können "
        "Wartezeit- und Häufigkeitsstatistiken stark verzerren."
    ),
    "pm_gb_workforce": (
        "**Besonderheit dieser Auswertung:** Ein 'Fall' (Case) ist kein Auftrag, "
        "sondern ein Arbeitstag eines Mitarbeiters (Fall-ID: emp{Nr}-{Datum}). "
        "Jede Zeile im Graphen zeigt, welche Tätigkeiten an einem Tag gebucht wurden.\n"
        "\n"
        "- **Schicht begonnen** — synthetisch erzeugt: 1 Sekunde vor der ersten "
        "Buchung des Tages; kein echter Datenpunkt\n"
        "- **{Aktivitätsname}** — gebuchte Tätigkeit aus ACTIVITIES; "
        "häufigste Typen in diesem System:\n"
        "  · *GLD (nur für GLD Mitarbeiter)* — dominierende interne Tätigkeitsart (66% der Buchungen)\n"
        "  · *IA Verwaltung / IA Planung / IA EDV* — Verwaltungs-, Planungs- und EDV-Arbeit "
        "auf internen Aufträgen\n"
        "  · *Planung, CAD* — Planungs- und Zeichenarbeiten\n"
        "- **{Aktivitätsname} (Ende)** — Ende der Tätigkeit; fehlt wenn kein Endzeitstempel "
        "gesetzt wurde (1,7% der Buchungen)\n"
        "- **Zeitbuchung** — Platzhalter: Buchung ohne zugewiesenen Tätigkeitstyp "
        "(4% der Buchungen — Datenqualitätslücke)\n"
        "- **Schicht beendet** — synthetisch erzeugt: 1 Sekunde nach der letzten "
        "Buchung des Tages\n"
        "\n"
        "Typischer Tag: Ø 2 Buchungen pro Mitarbeiter-Tag; 28 Mitarbeiter erfasst."
    ),
    "pm_gb_procurement": (
        "- **Bestellung erstellt** — Bestelldokument an Lieferant gesetzt\n"
        "- **Angebot eingegangen** — Spalte im System nie befüllt: diese Aktivität erscheint "
        "im echten Graphen nicht\n"
        "- **Lieferung angefordert** — Wunschlieferdatum an Lieferant kommuniziert "
        "(nur 18% der Bestellungen)\n"
        "- **Lieferung zugesagt** — Lieferant bestätigt sein Lieferdatum "
        "(nur 17% der Bestellungen)\n"
        "- **Lieferung auf Bestellung erfasst** — Lieferdatum direkt an der Bestellung "
        "eingetragen; das ist die häufigste Form des Wareneingangs (50% der Bestellungen)\n"
        "- **Wareneingang ins Lager** — formale Lagerbuchung über STOCKTRACKING; "
        "wird kaum genutzt (<1% der Bestellungen)\n"
        "- **Lieferantenrechnung eingegangen** — Eingangsrechnung verknüpft über "
        "Bestellnummer-Textabgleich; 48% der Bestellungen haben eine verknüpfte Rechnung\n"
        "- **Lieferantenrechnung Valutadatum** — Wertstellungsdatum der Bank für diese Rechnung\n"
        "- **Lieferant bezahlt** — Zahlung ausgeführt\n"
        "\n"
        "Hinweis: ~52% der Bestellungen haben keine verknüpfte Rechnung — "
        "entweder weil die Bestellung nie abgerechnet wurde oder weil die "
        "Bestellnummer auf der Lieferantenrechnung fehlt."
    ),
    "pm_gb_ap_invoice": (
        "- **Lieferantenrechnung eingegangen** — Rechnung physisch oder digital erhalten; "
        "ab hier läuft die Skonto-Frist\n"
        "- **Rechnung gebucht** — Rechnung im ERP erfasst; das ist das Datum auf dem Lieferantendokument\n"
        "- **Skonto-Frist 1 endet** — Rabattfenster des Lieferanten schließt sich: "
        "zahlt Ahrenfeld VOR diesem Datum, gibt es einen prozentualen Abzug; "
        "57% aller Eingangsrechnungen haben Skonto\n"
        "  → **Wichtig:** In der Abfolge zeigt die Reihenfolge von 'Zahlung freigegeben' "
        "und 'Skonto-Frist 1 endet', ob der Skonto genutzt wurde:\n"
        "    • Zahlung VOR Skonto-Frist = Skonto genutzt (79% der Skonto-Rechnungen)\n"
        "    • Zahlung NACH Skonto-Frist = Skonto verpasst, Geld verloren (21%)\n"
        "- **Valutadatum** — Wertstellungsdatum der Bank für die Buchung\n"
        "- **Zahlung freigegeben** — Zahlung ausgeführt; eine Rechnung kann mehrere "
        "Teilzahlungen haben"
    ),
    "pm_gb_ar_invoice": (
        "- **Rechnung entworfen** — Rechnungsdatensatz im System angelegt, noch nicht an Kunden gesendet\n"
        "- **Rechnung ausgestellt** — Rechnung offiziell ausgestellt; dieses Datum steht auf dem Dokument\n"
        "- **Skonto-Frist 1/2/3 endet** — Skonto-Fenster schließt sich: zahlt der Kunde bis hier, "
        "bekommt er einen prozentualen Rabatt; nur ~10% der Rechnungen haben Skonto\n"
        "- **Zahlung fällig** — erstes vertragliches Zahlungsziel\n"
        "- **Letzte Zahlung fällig** — letztes Zahlungsziel (bei Teilzahlungsvereinbarung)\n"
        "- **Valutadatum** — buchhalterisches Wertstellungsdatum der Bank\n"
        "- **Zahlung eingegangen** — tatsächlicher Geldeingang auf dem Konto (aus CUSTOMERPAYMENTS); "
        "eine Rechnung kann mehrere Teilzahlungen haben\n"
        "- **Zahlung verbucht** — Zahlung im ERP-System erfasst (administrativer Akt)\n"
        "- **Rechnung geschlossen** — Rechnung vollständig beglichen und abgeschlossen\n"
        "- **Mahnstufe 1** — erste Mahnung verschickt: Rechnung ist überfällig (16% aller Rechnungen)\n"
        "- **Mahnstufe 2** — zweite Mahnung: Eskalation (4% aller Rechnungen)\n"
        "- **Mahnstufe 3** — dritte Mahnung: erhöhtes Forderungsausfallrisiko (1% aller Rechnungen)"
    ),
    "pm_gb_order_status": (
        "- **Auftrag erstellt** — Auftrag neu im System angelegt\n"
        "- **Status: Planung** — Auftrag erfasst, noch kein Termin vergeben\n"
        "- **Status: Termin einplanbar** — bereit zur Terminplanung, Ressourcen noch offen\n"
        "- **Status: Termin vereinbart** — Kundentermin bestätigt, Arbeit noch nicht begonnen\n"
        "- **Status: Auftrag in Arbeit (Arbeitsnachweis)** — Handwerker aktiv auf der Baustelle, Stunden werden gebucht\n"
        "- **Status: Fertigungsstellungsanzeige** — Handwerker meldet Arbeit als erledigt; "
        "dieser Schritt gibt die Abrechnung frei — Wartezeit hier verzögert direkt die Rechnungsstellung\n"
        "- **Status: Auftrag beendet** — Arbeit offiziell abgeschlossen, Rechnung noch ausstehend\n"
        "- **Status: Arbeit nicht beendet** — Arbeit nicht fertiggestellt, Nacharbeit oder Abbruch nötig\n"
        "- **Status: Ersatzteile bestellen / bestellt** — Auftrag wartet auf Ersatzteillieferung\n"
        "- **Status: Abrechnung** — Rechnung wird vorbereitet\n"
        "- **Status: abgerechnet** — Rechnung erstellt und verbucht, Kundenzahlung noch ausstehend\n"
        "- **Status: Auftrag nicht erhalten / Preis zu hoch** — Angebot vom Kunden abgelehnt\n"
        "- **Status: Abgelegter Auftrag** — manuell abgelegt: Vorgang vollständig abgeschlossen\n"
        "- **Auftrag archiviert** — systemseitig aus dem aktiven Bestand entfernt"
    ),
    "pm_gb_order_type": (
        "- **Auftrag erstellt** — Auftrag oder Angebot neu im System angelegt\n"
        "- **Typ gesetzt: [Name]** — Auftragstyp erstmals vergeben "
        "(z.B. 'Angebot', 'Wartungsauftrag', 'Reparatur')\n"
        "- **Typ: [Alt] → [Neu]** — Auftragstyp geändert; "
        "der wichtigste Fall ist die Konvertierung eines Angebots zu einem bestätigten Auftrag "
        "— das ist der tatsächliche Verkaufsabschluss\n"
        "- **Auftrag archiviert** — systemseitig aus dem aktiven Bestand entfernt"
    ),
    "pm_gb_order_lifecycle": (
        "- **Auftrag erstellt** — Auftrag neu im System angelegt\n"
        "- **Status: [Name]** — Statuswechsel im Lebenszyklus "
        "(Planung → Termin → Baustelle → Fertigstellung → Abrechnung → Ablage)\n"
        "- **Status: Fertigungsstellungsanzeige** — Handwerker meldet Arbeit als erledigt; "
        "Wartezeit hier blockiert direkt die Rechnungsstellung\n"
        "- **Status: abgerechnet** — Rechnung erstellt und verbucht\n"
        "- **Status: Abgelegter Auftrag** — manuell abgelegt, Vorgang abgeschlossen\n"
        "- **Typ: [Alt] → [Neu]** — Auftragstyp geändert "
        "(z.B. Angebot → bestätigter Auftrag = Verkaufsabschluss)\n"
        "- **Auftrag archiviert** — systemseitig aus dem aktiven Bestand entfernt"
    ),
    "pm_gb_delivery_billing": (
        "**Was dieser Graph zeigt:** Den Weg eines Auftrags von der Auftragsbestätigung "
        "über Lieferung und Rechnungsstellung bis zur Kundenzahlung.\n"
        "\n"
        "**Wichtiger Datenbefund:** Das Kunden-Rechnungs- und Zahlungsmodul "
        "(CUSTOMERINVOICE / CUSTOMERPAYMENTS) ist in dieser Datenbank nahezu leer — "
        "nur 10 von 18.621 Aufträgen haben eine verknüpfte Kundenrechnung. "
        "Der Graph zeigt daher hauptsächlich Meilenstein-Daten aus dem ORDERS-Datensatz. "
        "Die 'echte' Rechnungskette wird vermutlich außerhalb dieses Systems verwaltet.\n"
        "\n"
        "**Aktivitäten im Graphen:**\n"
        "- **Auftrag erstellt** — Auftrag im System angelegt (100% aller Fälle)\n"
        "- **Auftrag bestätigt** — Auftragsbestätigung an den Kunden (70% der Aufträge; "
        "Ø 14 Tage nach Erstellung)\n"
        "- **Lieferschein erstellt** — Lieferschein zur Baustelle ausgestellt "
        "(24% der Aufträge; aus DELIVERYNOTES)\n"
        "- **Wareneingang bestätigt** — Eingangsbestätigung beim Kunden "
        "(praktisch nie befüllt — DNO_RECEIPTDATE ist in < 0,01% der Fälle gesetzt; "
        "diese Aktivität erscheint im Graph kaum)\n"
        "- **Rechnungsdatum gesetzt** — Rechnungsdatum am Auftrag eingetragen "
        "(64% der Aufträge; Ø 64 Tage nach Erstellung; "
        "Fallback-Aktivität da CUSTOMERINVOICE leer ist)\n"
        "- **Rechnung — [Typ]** — Kundenrechnung aus dem Rechnungsmodul; "
        "Typen: 'Vorauszahlungsvereinbarung' oder 'Storno/Gutschrift absolut' "
        "(zusammen nur 10 Aufträge — statistisch nicht auswertbar)\n"
        "- **Kundenzahlung eingegangen** — Zahlung im ERP verbucht (10 Aufträge — "
        "erscheint im Graph nicht aussagekräftig)\n"
        "- **Auftrag archiviert** — systemseitig abgeschlossen (72% der Aufträge; "
        "Ø 89 Tage nach Erstellung)\n"
        "\n"
        "**Kernbotschaft für Interpretationen:** Die aussagekräftigsten Wartezeiten "
        "in diesem Graphen sind Erstellung → Bestätigung (Ø 14 Tage), "
        "Bestätigung → Rechnungsdatum (ca. 50 Tage) und "
        "Rechnungsdatum → Archivierung (ca. 25 Tage). "
        "Fehlende Zahlungsdaten bedeuten nicht, dass nicht bezahlt wurde — "
        "nur dass das ERP-Zahlungsmodul nicht genutzt wird."
    ),
}

# Compact per-activity meanings for inline bottleneck enrichment.
# Keys must match the exact activity strings in the event log.
# "Typ: ..." and "Typ gesetzt: ..." are handled via prefix matching in the prompt builder.
_ACTIVITY_MEANINGS: Dict[str, Dict[str, str]] = {
    "pm_gb_workforce": {
        "Schicht begonnen":                       "synthetischer Schichtstart (kein echter Datenpunkt)",
        "Schicht beendet":                        "synthetisches Schichtende (kein echter Datenpunkt)",
        "Zeitbuchung":                            "Buchung ohne Tätigkeitstyp — Datenqualitätslücke",
        "GLD (nur für GLD Mitarbeiter)":          "interne GLD-Tätigkeit (66% aller Buchungen)",
        "967 IA Verwaltung (interne Aufträge)":   "Verwaltungsarbeit auf internem Auftrag",
        "IA Planung (nur für interne Aufträge)":  "Planungsarbeit auf internem Auftrag",
        "968 IA EDV (interne Aufträge)":          "EDV-/IT-Arbeit auf internem Auftrag",
        "Planung":                                "Planungsarbeit",
        "CAD":                                    "CAD-Zeichenarbeit",
    },
    "pm_gb_procurement": {
        "Bestellung erstellt":               "Bestelldokument platziert",
        "Lieferung angefordert":             "Wunschtermin an Lieferant (18% der Bestellungen)",
        "Lieferung zugesagt":                "Lieferant bestätigt Termin (17%)",
        "Lieferung auf Bestellung erfasst":  "Wareneingang auf Bestellung (50%)",
        "Wareneingang ins Lager":            "formale Lagerbuchung (< 1% — selten genutzt)",
        "Lieferantenrechnung eingegangen":   "Eingangsrechnung erhalten (48% der Bestellungen)",
        "Lieferantenrechnung Valutadatum":   "Wertstellungsdatum Bank",
        "Lieferant bezahlt":                 "Zahlung ausgeführt",
    },
    "pm_gb_ap_invoice": {
        "Lieferantenrechnung eingegangen": "erhalten, Skonto-Frist beginnt",
        "Rechnung gebucht":                "im ERP erfasst",
        "Skonto-Frist 1 endet":            "Rabattfenster schließt — zahlt Ahrenfeld danach, ist der Skonto verloren",
        "Skonto-Frist 2 endet":            "2. Rabattfenster schließt",
        "Zahlung fällig":                  "Zahlungsziel (selten gesetzt)",
        "Valutadatum":                     "Wertstellungsdatum Bank",
        "Zahlung freigegeben":             "Zahlung ausgeführt",
    },
    "pm_gb_ar_invoice": {
        "Rechnung entworfen":       "im System angelegt, noch nicht gesendet",
        "Rechnung ausgestellt":     "offiziell ausgestellt, Zahlungsfrist läuft",
        "Skonto-Frist 1 endet":     "Rabattfenster schließt sich",
        "Skonto-Frist 2 endet":     "2. Rabattfenster schließt sich",
        "Skonto-Frist 3 endet":     "3. Rabattfenster schließt sich",
        "Zahlung fällig":           "vertragliches Zahlungsziel",
        "Letzte Zahlung fällig":    "letztes Zahlungsziel",
        "Valutadatum":              "Wertstellungsdatum Bank",
        "Zahlung eingegangen":      "Geldeingang auf Konto",
        "Zahlung verbucht":         "im ERP erfasst",
        "Rechnung geschlossen":     "vollständig beglichen",
        "Mahnstufe 1":              "erste Mahnung — Rechnung überfällig",
        "Mahnstufe 2":              "zweite Mahnung — Eskalation",
        "Mahnstufe 3":              "dritte Mahnung — Forderungsausfallrisiko",
    },
    "pm_gb_order_status": {
        "Auftrag erstellt":                            "neu angelegt",
        "Status: Planung":                             "kein Termin vergeben",
        "Status: Termin einplanbar":                   "bereit zur Terminplanung",
        "Status: Termin vereinbart":                   "Termin bestätigt, Arbeit nicht begonnen",
        "Status: Auftrag in Arbeit (Arbeitsnachweis)": "Handwerker auf Baustelle",
        "Status: Fertigungsstellungsanzeige":          "Arbeit erledigt, Abrechnung steht aus",
        "Status: Auftrag beendet":                     "abgeschlossen, Rechnung ausstehend",
        "Status: Arbeit nicht beendet":                "nicht fertiggestellt",
        "Status: Ersatzteile bestellen":               "wartet auf Ersatzteilbestellung",
        "Status: Ersatzteile bestellt":                "wartet auf Ersatzteillieferung",
        "Status: Abrechnung":                          "Rechnung in Vorbereitung",
        "Status: abgerechnet":                         "Rechnung verbucht, Zahlung ausstehend",
        "Status: Auftrag nicht erhalten":              "Angebot abgelehnt",
        "Status: Preis zu hoch":                       "Angebot wegen Preis abgelehnt",
        "Status: Abgelegtes Angebot":                  "Angebot abgelegt",
        "Status: Abgelegte Reklamation":               "Reklamation abgelegt",
        "Status: Abgelegter Auftrag":                  "manuell abgelegt, abgeschlossen",
        "Auftrag archiviert":                          "systemseitig archiviert",
    },
    "pm_gb_order_type": {
        "Auftrag erstellt":  "neu angelegt",
        "Auftrag archiviert": "systemseitig archiviert",
        # "Typ: ..." / "Typ gesetzt: ..." matched via prefix in the prompt builder
    },
    "pm_gb_order_lifecycle": {
        "Auftrag erstellt":                            "neu angelegt",
        "Status: Planung":                             "kein Termin vergeben",
        "Status: Termin vereinbart":                   "Termin bestätigt, Arbeit nicht begonnen",
        "Status: Auftrag in Arbeit (Arbeitsnachweis)": "Handwerker auf Baustelle",
        "Status: Fertigungsstellungsanzeige":          "Arbeit erledigt, Abrechnung steht aus",
        "Status: Auftrag beendet":                     "abgeschlossen, Rechnung ausstehend",
        "Status: Abrechnung":                          "Rechnung in Vorbereitung",
        "Status: abgerechnet":                         "Rechnung verbucht, Zahlung ausstehend",
        "Status: Abgelegter Auftrag":                  "manuell abgelegt, abgeschlossen",
        "Auftrag archiviert":                          "systemseitig archiviert",
    },
    "pm_gb_field_craftsman": {
        "Auftrag geöffnet":                          "synthetischer Startpunkt (kein echter Datenpunkt)",
        "Auftrag abgeschlossen":                     "synthetischer Endpunkt (kein echter Datenpunkt)",
        "Fotomaterial — Aufgerufen":                 "Fotodokumentation geöffnet (38% aller Zugriffe)",
        "C Leistungsnachweis Ablage — Aufgerufen":   "Leistungsnachweis-Archiv geöffnet (36%)",
        "Dokument — Aufgerufen":                     "Dokument ohne zugewiesene Gruppe geöffnet (13%)",
        "C Abnahmeschein — Aufgerufen":              "Abnahme-/Unterschriftsdokument geöffnet (4%)",
        "Wartungslisten — Aufgerufen":               "Wartungscheckliste geöffnet (3%)",
        "Grundrisse / Lagepläne — Aufgerufen":       "Baupläne auf Baustelle geöffnet (2%)",
        "C Grüne Karte — Aufgerufen":                "regulatorisches Compliance-Dokument geöffnet (1%)",
    },
    "pm_gb_delivery_billing": {
        "Auftrag erstellt":              "Auftrag im System angelegt",
        "Auftrag bestätigt":             "Auftragsbestätigung an Kunden (Ø 14 Tage nach Erstellung)",
        "Lieferschein erstellt":         "Lieferschein ausgestellt — nur 24% der Aufträge",
        "Wareneingang bestätigt":        "Eingangsbestätigung Kunde — im System praktisch nie gesetzt",
        "Rechnungsdatum gesetzt":        "Rechnungsdatum am Auftrag eingetragen (Ø 64 Tage nach Erstellung)",
        "Rechnung — Vorauszahlungsvereinbarung": "Vorauszahlungsrechnung — Randfall (6 Aufträge gesamt)",
        "Rechnung — Storno/Gutschrift absolut":  "Stornorechnung — Randfall (4 Aufträge gesamt)",
        "Rechnung — Standardrechnung":   "Standardrechnung aus dem ERP-Rechnungsmodul",
        "Kundenzahlung eingegangen":     "Zahlung im ERP verbucht — Modul kaum genutzt (10 Fälle)",
        "Auftrag archiviert":            "systemseitig abgeschlossen (Ø 89 Tage nach Erstellung)",
    },
}

# Expected happy-path sequence per perspective.
# Used to classify top variants as Normalablauf / Abkürzung / Rückläufer / Abbruch.
# pm_gb_order_type is omitted — type names are dynamic and have no fixed happy path.
_HAPPY_PATHS: Dict[str, List[str]] = {
    "pm_gb_procurement": [
        "Bestellung erstellt",
        "Lieferung auf Bestellung erfasst",
        "Lieferantenrechnung eingegangen",
        "Lieferant bezahlt",
    ],
    "pm_gb_ar_invoice": [
        "Rechnung entworfen",
        "Rechnung ausgestellt",
        "Zahlung fällig",
        "Zahlung eingegangen",
        "Zahlung verbucht",
        "Rechnung geschlossen",
    ],
    "pm_gb_order_status": [
        "Auftrag erstellt",
        "Status: Planung",
        "Status: Termin vereinbart",
        "Status: Auftrag in Arbeit (Arbeitsnachweis)",
        "Status: Fertigungsstellungsanzeige",
        "Status: abgerechnet",
        "Status: Abgelegter Auftrag",
        "Auftrag archiviert",
    ],
    "pm_gb_order_lifecycle": [
        "Auftrag erstellt",
        "Status: Planung",
        "Status: Termin vereinbart",
        "Status: Auftrag in Arbeit (Arbeitsnachweis)",
        "Status: Fertigungsstellungsanzeige",
        "Status: abgerechnet",
        "Status: Abgelegter Auftrag",
        "Auftrag archiviert",
    ],
    # Lieferschein is the ideal step but only 24% of orders have it.
    # The classifier will mark orders without it as "Abkürzung" — intentional,
    # since skipping the delivery note is a data-quality gap worth flagging.
    "pm_gb_delivery_billing": [
        "Auftrag erstellt",
        "Auftrag bestätigt",
        "Lieferschein erstellt",
        "Rechnungsdatum gesetzt",
        "Auftrag archiviert",
    ],
}


def activity_glossary_for(perspective_id: Optional[str]) -> str:
    """Return the pre-formatted activity-glossary block for injection into the prompt.
    Returns '' for perspectives that don't have one."""
    return _ACTIVITY_GLOSSARIES.get(perspective_id or "", "")


def activity_meanings_for(perspective_id: Optional[str]) -> Dict[str, str]:
    """Return {activity_name: short_description} for inline bottleneck enrichment.
    Returns {} for perspectives that don't have one."""
    return _ACTIVITY_MEANINGS.get(perspective_id or "", {})


def happy_path_for(perspective_id: Optional[str]) -> List[str]:
    """Return the expected happy-path activity sequence for a perspective.
    Returns [] for perspectives that don't have a declared happy path."""
    return _HAPPY_PATHS.get(perspective_id or "", [])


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
