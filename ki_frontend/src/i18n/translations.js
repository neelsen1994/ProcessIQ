export const translations = {
  de: {
    // AppBar / nav
    search: "Suchen…",
    profile: "Profil",
    myAccount: "Mein Konto",
    messages: "Nachrichten",
    notifications: "Benachrichtigungen",
    home: "Startseite",
    processMining: "Übersicht",
    reports: "Berichte",
    language: "Sprache",

    // Filters
    filters: "Filter",
    startDate: "Startdatum",
    endDate: "Enddatum",
    startActivity: "Erster Schritt",
    endActivity: "Letzter Schritt",
    all: "Alle",
    dataSource: "Prozessperspektive / Typ",
    chartType: "Diagrammtyp",
    softwarePartner: "Handwerksbetrieb",
    noDataSourceForPartner: "Für diesen Partner ist noch keine Datenquelle angebunden.",
    pmFilters: "PM-Filter",
    applyFilter: "Aktualisieren",
    createReport: "KI-Einblicke",

    // Cards
    totalCases: "Vorgänge",
    avgDuration: "Ø Vorgangsdauer",
    completionRate: "Abschlussquote",
    filteredPaths: "Wiederholungen",
    daysUnit: "Tage",

    // Card descriptions (shown in popover on click)
    totalCases_desc: "Anzahl der analysierten Vorgänge in dieser Perspektive — z. B. Rechnungen, Projekte oder Bestellungen.",
    avgDuration_desc: "Durchschnittliche Zeit zwischen der ersten und letzten erfassten Aktivität eines Vorgangs. Ausreißer (z. B. sehr alte Datensätze) können diesen Wert stark beeinflussen.",
    completionRate_desc: "Anteil der Vorgänge, die den erwarteten Prozess vollständig durchlaufen haben.\n\nGezählt werden:\n• Normalablauf — alle Schritte wurden in der richtigen Reihenfolge durchgeführt\n• Abkürzung — einige Zwischenschritte wurden übersprungen, das Ziel aber erreicht\n\nNicht gezählt werden:\n• Abbruch — der Vorgang endete, bevor der letzte Schritt erreicht wurde\n• Rückläufer — eine Aktivität wurde rückwärts wiederholt (z. B. Rechnung nach Zahlung neu erstellt)",
    filteredPaths_desc: "Anzahl der erkannten Aktivitätsschleifen im Prozessmodell. Eine Schleife bedeutet, dass ein Schritt in einem Vorgang wiederholt wurde — z. B. eine Rechnung mehrfach erstellt oder ein Auftrag mehrfach bearbeitet wurde.",

    // Panels
    aiInsights: "KI-gestützte Erkenntnisse",
    simpleMode: "Einfach",
    detailedMode: "Detailliert",
    noGraph: "Noch keine Auswertung. Filter anwenden oder den Assistenten fragen.",
    loadingInsights: "Einblicke werden geladen...",
    startHint: "Wählen Sie einen Filter oder fragen Sie den Assistenten.",
    error: "Fehler",

    // Chatbot
    chatbotTitle: "Geschäftsassistent",
    chatbotGreeting: "Hallo! Ich bin Ihr Geschäftsassistent. Wie kann ich Ihnen helfen?",
    chatPlaceholder: "Frage stellen...",
    send: "Senden",

    // Chatbot examples tooltip
    exampleQuestions: "Beispiel-Fragen:",
    exampleQ1: "„Wie war der Umsatz im letzten Monat?\"",
    exampleQ2: "„Welche Aufträge sind überfällig?\"",
    exampleQ3: "„Wo sind die Schwachstellen in meinen Abläufen?\"",
    exampleQ4: "„Welche Kunden bringen den meisten Gewinn?\"",

    // Project / partner dropdown values
    electrician: "Elektriker",
    heating: "Heizungsbauer",
    tiler: "Fliesenleger",
    woodworking: "Holzverarbeitung",
    windowBuilder: "Fensterbauer",

    // Start/End activity values
    actCreateOffer: "Angebot Erstellen",
    actCreateProject: "Projekt Anlegen",
    actInvoicePaid: "Rechnung Bezahlt",
    actInProgress: "in Arbeit",

    // Chart types
    chartHnet: "Heuristics Nets",
    chartDfg: "DFG",
    chartPt: "Process Tree",
    chartBpmn: "BPMN",

    // Case-ID dropdown (inside graph view)
    caseId: "Fall-ID",
    allCases: "Alle Fälle",
    noCases: "Keine Fälle",
    caseIdTruncatedNoOpts: "Keine Treffer (Liste gekürzt)",
    filterIgnoredCase: "Wird ignoriert (Fall-ID gewählt)",

    // Interactive process graph (SVG)
    dependencyThreshold: "Abhängigkeitsschwelle",
    dependencyThresholdHint: "Höher = nur dominante Übergänge anzeigen.",
    graphClickHint: "Klicke auf eine Aktivität oder einen Pfeil für Details",
    activityDetails: "Aktivität",
    transitionDetails: "Übergang",
    startsWith: "Startet mit",
    endsWith: "Endet mit",
    transitionsLabel: "Übergänge",
    events: "Ereignisse",
    cases: "Fälle",
    showingFirst: "erste",
    zoomIn: "Vergrößern",
    zoomOut: "Verkleinern",
    reset: "Zurücksetzen",
    legendTitle: "Legende",
    legendStart: "Prozessstart",
    legendEnd: "Prozessende",
    legendActivity: "Aktivität",
    legendTransition: "Übergang",

    // ER diagram
    tabProcessGraph: "Arbeitsablauf",
    tabErDiagram: "ER-Diagramm",
    tabBiOverview: "Self-Service BI",

    // BI overview tab
    noBiData: "Noch keine BI-Daten. Bitte zuerst einen Bericht erstellen.",
    biPickPerspective: "Bitte zuerst eine Perspektive auswählen.",
    biActivityFrequency: "Aktivitätshäufigkeit (Top)",
    biWaitingTimeTop: "Längste Wartezeiten (Mittelwert)",
    biThroughputMonthly: "Ereignisse pro Monat",
    biCaseDurationSummary: "Falldauer-Übersicht",
    biTopVariants: "Häufigste Prozessvarianten",
    biTablesByRows: "Tabellen nach Zeilenanzahl",
    biEvents: "Ereignisse",
    biMeanWait: "Mittl. Wartezeit",
    biCases: "Fälle",
    biVariant: "Variante",
    biVariantRank: "Variante (Rang)",
    biRowCount: "Zeilen",
    totalEvents: "Ereignisse gesamt",
    nActivities: "Aktivitäten",
    nVariants: "Varianten",
    avgCaseDurationDays: "Ø Falldauer (Tage)",
    medianCaseDurationDays: "Median Falldauer (Tage)",
    p95CaseDurationDays: "P95 Falldauer (Tage)",
    reworkRate: "Nacharbeitsquote",
    biOpenInvoices: "Offene Rechnungen",
    biMonthlyRevenue: "Monatsumsatz",
    biOverdueBills: "Überfällige Rechnungen",
    biAvgPaymentDelay: "Ø Zahlungsverzug",
    biTeamPerformance: "Team-Leistung",

    // Finance tab charts
    finInvoiceStatus: "Rechnungsstatus-Verteilung",
    finOverdueByAge: "Überfällige Rechnungen nach Alter",
    finCostCenter: "Kosten nach Kostenstelle",
    finQuarterlyHeatmap: "Quartalsheatmap nach Kostenstelle",
    finMonthlyTrend: "Monatlicher Kostentrend",

    // Clients tab KPIs + charts
    biRecurringClients: "Stammkunden",
    biAvgProjectValue: "Ø Projektwert",
    biBigProjects: "Großprojekte",
    biTopRegion: "Top-Region",
    cliNewVsRecurring: "Neu vs. Stammkunden nach Projektgröße",
    cliGeoDistribution: "Geografische Verteilung",
    cliProjectValueTime: "Ø Projektwert im Zeitverlauf",
    cliProjectSizes: "Projektgrößen-Verteilung",

    // Coworkers tab KPIs + charts
    biAvgPerformance: "Ø Leistung",
    biAbsenceRate: "Abwesenheitsquote",
    biUtilization: "Auslastung",
    biNonProductiveShare: "Nicht-Produktiv-Anteil",
    cowProductivity: "Teamleistung im Zeitverlauf",
    cowProdPie: "Produktiv vs. Nicht-Produktiv",
    cowNpTrend: "Nicht-Produktiv-Zeit (%)",
    cowHeatmap: "Heatmap: Team × Monat",
    cowAbsence: "Abwesenheitstrend",
    cowComparison: "Teamvergleich",

    // Material tab KPIs + charts
    biTotalMaterial: "Materialeinsatz gesamt",
    biAvgMaterialRatio: "Ø Materialanteil",
    biTopSupplier: "Top-Lieferant",
    biProcurementItems: "Beschaffungspositionen",
    matConsumption: "Materialverbrauch nach Projekt",
    matYearlySplit: "Material vs. Lohn im Jahresverlauf",
    matProcurement: "Beschaffungsübersicht",
    matSuppliers: "Lieferantenaktivität",
    matPctDist: "Materialanteil-Verteilung",
    matScatter: "Materialkosten vs. Umsatz je Projekt",

    // Sales tab KPIs + charts
    biTotalRevenue: "Gesamtumsatz",
    biCollectionRate: "Inkassoquote",
    biOutstanding: "Offene Forderungen",
    biTopClient: "Top-Kunde",
    salTopClients: "Top-Kunden nach Umsatz",
    salRevenueTrend: "Umsatztrend",
    salByCountry: "Umsatz nach Land",
    salRevPie: "Neu vs. Stammkunden (Umsatz)",
    salCollRate: "Inkassoquoten-Histogramm",

    // Shared filter labels
    biYearRange: "Jahreszeitraum",
    biQuarters: "Quartale",
    biInvStatuses: "Rechnungsstatus",
    biCostCenters: "Kostenstellen",
    biCountries: "Länder",
    biCustType: "Kundentyp",
    biCustAll: "Alle",
    biCustRecurring: "Nur Stammkunden",
    biCustNew: "Nur Neukunden",
    biProjectSizes: "Projektgrößen",
    biMinProjects: "Min. Projekte",
    biMinValue: "Min. Projektwert (€)",
    biTeamsList: "Teams",
    biMonths: "Monate",
    biMinTeamSize: "Min. Teamgröße",
    biMinMaterial: "Min. Material (€)",
    biTopNProjects: "Top-N Projekte",
    biTopNSuppliers: "Top-N Lieferanten",
    biProcAgg: "Beschaffungsaggregation",
    biMinRevenue: "Min. Umsatz (€)",
    biTopNClients: "Top-N Kunden",
    biSortMetric: "Sortierung nach",

    erMode: "Beziehungsmodus",
    erFilterAll: "Alle",
    erFilterDeclared: "Nur deklarierte FKs",
    erFilterDataValidated: "Datenvalidiert",
    erFilterNameMatch: "Abgeleitet (Namensübereinstimmung)",
    erFilterFuzzyPattern: "Abgeleitet (unscharfes Muster)",
    erRowLimit: "Zeilen",
    erReload: "Neu laden",
    erDownload: "HTML herunterladen",
    erDownloadTooltip: "Eigenständige HTML-Datei mit eingebetteten Zeilen herunterladen",
    erRowsLoaded: "Zeilen geladen",
    downloadSvg: "SVG herunterladen",
    downloadPng: "PNG herunterladen",
    close: "Schließen",

    // GraphCarousel slide descriptions
    carouselDescriptions: [
      `### Prozessgraphen
#### 1. Heuristics Miner

Der Heuristics Miner ist ein Verfahren zur Prozessmodellierung aus Event-Logs. Er erkennt häufige Muster und Abhängigkeiten zwischen Aktivitäten – auch bei unvollständigen oder unregelmäßigen Prozessdaten.

#### 2. DFG (Direkt-Folge-Graph)

Ein Direkt-Folge-Graph zeigt, welche Aktivität direkt auf eine andere folgt. Knoten stellen Aktivitäten dar, Pfeile die Reihenfolge der Ausführung. Er eignet sich zur explorativen Analyse von Prozessabläufen.

#### 3. Prozessbaum

Ein Prozessbaum ist ein hierarchisches Modell mit strukturierten Operatoren wie Sequenz, Auswahl, Parallelität oder Schleife. Er ist leicht interpretierbar und beschreibt stets einen wohlgeformten Prozess.

#### 4. BPMN (Business Process Model and Notation)

BPMN ist eine standardisierte visuelle Modellierungssprache für Geschäftsprozesse. Sie verwendet flussdiagrammartige Symbole (Aktivitäten, Gateways, Ereignisse) für ein gemeinsames Prozessverständnis.`,

      `### Durchschnittliche Wartezeit pro Aktivität
#### Beschreibung:
Dieses Balkendiagramm zeigt die mittlere Wartezeit je Aktivität über alle Prozessfälle. Es hebt hervor, welche Schritte die längsten Verzögerungen verursachen.

#### Erkenntnisse:

- Aktivitäten wie „Angebot erstellen" und „Rechnung bezahlt" weisen die höchsten mittleren Wartezeiten auf.

- Diese Schritte sind kritische Engpässe, die maßgeblich zur Prozessineffizienz beitragen.

- Verzögerungen können durch manuelle Genehmigungen, Ressourcenprobleme oder abteilungsübergreifende Abstimmung entstehen.

- Die Beseitigung dieser Engpässe wirkt sich stark auf die Reduktion der Gesamtprozesszeit aus.`,

      `### Wartezeit vs. Falldurchlaufzeit (Streudiagramm)
#### Beschreibung:
Dieses Streudiagramm vergleicht die mittlere Wartezeit pro Fall (x-Achse) mit der gesamten Durchlaufzeit (y-Achse). Jeder Punkt steht für einen einzelnen Prozessfall.

#### Erkenntnisse:

- Ein klarer Aufwärtstrend zeigt, dass längere Wartezeiten stark mit längeren Gesamtdauern korrelieren.

- Leerlaufzeiten – nicht die eigentliche Arbeit – sind der Haupttreiber für lange Prozessabschlüsse.

- Schnellere Übergaben und kürzere Wartezeiten zwischen Aktivitäten verkürzen die Ende-zu-Ende-Laufzeit erheblich.

- Optimierungen bei Übergaben und Genehmigungen haben den größten Effekt auf die Prozessleistung.`,

      `### Verteilung der Wartezeiten (Tage) über Aktivitäten
#### Beschreibung:
Dieses Histogramm zeigt die Gesamtverteilung der Wartezeiten zwischen Aktivitäten. Jeder Balken gibt an, wie viele Aktivitäten in einen bestimmten Wartezeit-Bereich fallen.

#### Erkenntnisse:

- Die meisten Aktivitäten haben relativ kurze Wartezeiten.

- Ein erkennbarer Ausläufer zu sehr langen Wartezeiten deutet auf erhebliche Verzögerungen in einzelnen Fällen hin.

- Diese Ausreißer weisen auf Engpässe oder Leerlaufphasen in bestimmten Prozessschritten hin.

- Die Reduzierung dieser langen Wartezeiten kann die Gesamtprozessleistung deutlich verbessern.`,

      `### Top-10 häufigste Übergänge
#### Beschreibung:
Dieses horizontale Balkendiagramm zeigt die zehn häufigsten Übergänge zwischen Aktivitäten im Prozessverlauf.

#### Erkenntnisse:

- Die häufigsten Übergänge bilden den Kernpfad des Prozesses ab.

- Seltene Übergänge können auf Ausnahmen, Nacharbeit oder Sonderfälle hinweisen.

- Die Analyse seltener Übergänge hilft, Prozessabweichungen zu erkennen und die Ausführung zu standardisieren.

- Das Verständnis dieser Übergänge kann Automatisierungs- und Vereinfachungsmaßnahmen leiten.`,

      `### Verteilung der Falldurchlaufzeiten

#### Beschreibung:
Dieses Histogramm zeigt die Verteilung der Gesamtdauer aller Fälle – wie lange jedes Projekt oder jeder Vorgang vom Start bis zum Abschluss dauert.

#### Erkenntnisse:

- Die meisten Fälle werden in relativ kurzer Zeit abgeschlossen (ca. ein Monat), einige dauern jedoch deutlich länger – bis zu mehreren Jahren.

- Die große Differenz zwischen Median- und Maximaldauer deutet auf eine hohe Prozessvariabilität hin.

- Langläufer werden häufig durch ausgedehnte Wartezeiten oder wiederholte Nacharbeit verursacht.

- Die Untersuchung dieser Ausreißer kann strukturelle Ineffizienzen und Verbesserungspotenziale aufzeigen.`,
    ],
  },
  en: {
    search: "Search…",
    profile: "Profile",
    myAccount: "My account",
    messages: "Messages",
    notifications: "Notifications",
    home: "Home",
    processMining: "Overview",
    reports: "Reports",
    language: "Language",

    filters: "Filters",
    startDate: "Start date",
    endDate: "End date",
    startActivity: "First step",
    endActivity: "Last step",
    all: "All",
    dataSource: "Process Perspective / Type",
    chartType: "Chart type",
    softwarePartner: "Craftsmen Company",
    noDataSourceForPartner: "No data source is connected for this partner yet.",
    pmFilters: "PM Filters",
    applyFilter: "Refresh",
    createReport: "AI Insights",

    totalCases: "Processes",
    avgDuration: "Avg. process time",
    completionRate: "Completion rate",
    filteredPaths: "Reworks",
    daysUnit: "days",

    // Card descriptions (shown in popover on click)
    totalCases_desc: "Number of individual cases analyzed in this perspective — e.g. orders, invoices, or projects.",
    avgDuration_desc: "Average time between the first and last recorded activity per case. Outliers (e.g. very old records) can significantly skew this value.",
    completionRate_desc: "Share of cases that completed the expected process.\n\nCounted as complete:\n• Normalablauf — all steps followed in the correct order\n• Abkürzung — some middle steps skipped, but the end was still reached\n\nNot counted:\n• Abbruch — the case stopped before reaching the final step(s)\n• Rückläufer — an activity was repeated in reverse order (e.g. invoice recreated after payment)",
    filteredPaths_desc: "Number of activity loops detected in the process model. A loop means a step was repeated within a case — e.g. an invoice created more than once or an order reworked multiple times.",

    aiInsights: "AI-powered insights",
    simpleMode: "Simple",
    detailedMode: "Detailed",
    noGraph: "No results yet. Apply filters or ask the assistant.",
    loadingInsights: "Loading insights...",
    startHint: "Pick a filter or ask the assistant to begin.",
    error: "Error",

    chatbotTitle: "Business Assistant",
    chatbotGreeting: "Hi! I'm your business assistant. How can I help?",
    chatPlaceholder: "Ask a question...",
    send: "Send",

    exampleQuestions: "Example questions:",
    exampleQ1: "\"How was revenue last month?\"",
    exampleQ2: "\"Which jobs are overdue?\"",
    exampleQ3: "\"Where are the trouble spots in my workflow?\"",
    exampleQ4: "\"Which customers bring the most profit?\"",

    electrician: "Electrician",
    heating: "Heating builder",
    tiler: "Tiler",
    woodworking: "Woodworking",
    windowBuilder: "Window builder",

    actCreateOffer: "Create offer",
    actCreateProject: "Create project",
    actInvoicePaid: "Invoice paid",
    actInProgress: "In progress",

    chartHnet: "Heuristics Nets",
    chartDfg: "DFG",
    chartPt: "Process Tree",
    chartBpmn: "BPMN",

    caseId: "Case ID",
    allCases: "All cases",
    noCases: "No cases",
    caseIdTruncatedNoOpts: "No matches (list truncated)",
    filterIgnoredCase: "Ignored (case ID selected)",

    // Interactive process graph (SVG)
    dependencyThreshold: "Dependency threshold",
    dependencyThresholdHint: "Higher = show only dominant transitions.",
    graphClickHint: "Click an activity or an arrow for details",
    activityDetails: "Activity",
    transitionDetails: "Transition",
    startsWith: "Starts with",
    endsWith: "Ends with",
    transitionsLabel: "transitions",
    events: "events",
    cases: "cases",
    showingFirst: "first",
    zoomIn: "Zoom in",
    zoomOut: "Zoom out",
    reset: "Reset",
    legendTitle: "Legend",
    legendStart: "Process start",
    legendEnd: "Process end",
    legendActivity: "Activity",
    legendTransition: "Transition",

    tabProcessGraph: "Workflow",
    tabErDiagram: "ER diagram",
    tabBiOverview: "Self Service BI",

    // BI overview tab
    noBiData: "No BI data yet. Generate a report first.",
    biPickPerspective: "Pick a perspective first.",
    biActivityFrequency: "Top activities by frequency",
    biWaitingTimeTop: "Longest waiting times (mean)",
    biThroughputMonthly: "Events per month",
    biCaseDurationSummary: "Case duration summary",
    biTopVariants: "Most frequent process variants",
    biTablesByRows: "Tables by row count",
    biEvents: "Events",
    biMeanWait: "Mean wait",
    biCases: "Cases",
    biVariant: "Variant",
    biVariantRank: "Variant (rank)",
    biRowCount: "Rows",
    totalEvents: "Total events",
    nActivities: "Activities",
    nVariants: "Variants",
    avgCaseDurationDays: "Avg. case duration (days)",
    medianCaseDurationDays: "Median case duration (days)",
    p95CaseDurationDays: "P95 case duration (days)",
    reworkRate: "Rework rate",
    biOpenInvoices: "Open Invoices",
    biMonthlyRevenue: "Monthly Revenue",
    biOverdueBills: "Overdue Bills",
    biAvgPaymentDelay: "Avg. Payment Delay",
    biTeamPerformance: "Team Performance",

    // Finance tab charts
    finInvoiceStatus: "Invoice Status Distribution",
    finOverdueByAge: "Overdue Bills by Age Bucket",
    finCostCenter: "Costs by Cost Center",
    finQuarterlyHeatmap: "Quarterly Cost Heatmap",
    finMonthlyTrend: "Monthly Cost Trend",

    // Clients tab KPIs + charts
    biRecurringClients: "Recurring Clients",
    biAvgProjectValue: "Avg. Project Value",
    biBigProjects: "Big Projects",
    biTopRegion: "Top Region",
    cliNewVsRecurring: "New vs. Recurring by Project Size",
    cliGeoDistribution: "Geographic Distribution",
    cliProjectValueTime: "Avg. Project Value Over Time",
    cliProjectSizes: "Project Size Distribution",

    // Coworkers tab KPIs + charts
    biAvgPerformance: "Avg. Performance",
    biAbsenceRate: "Absence Rate",
    biUtilization: "Utilization",
    biNonProductiveShare: "Non-Productive Share",
    cowProductivity: "Team Performance Over Time",
    cowProdPie: "Productive vs. Non-Productive",
    cowNpTrend: "Non-Productive Time (%)",
    cowHeatmap: "Heatmap: Team × Month",
    cowAbsence: "Absence Trend",
    cowComparison: "Team Comparison",

    // Material tab KPIs + charts
    biTotalMaterial: "Total Material Cost",
    biAvgMaterialRatio: "Avg. Material Ratio",
    biTopSupplier: "Top Supplier",
    biProcurementItems: "Procurement Items",
    matConsumption: "Material Consumption by Project",
    matYearlySplit: "Material vs. Labour by Year",
    matProcurement: "Procurement Overview",
    matSuppliers: "Supplier Activity",
    matPctDist: "Material Ratio Distribution",
    matScatter: "Material Cost vs. Revenue per Project",

    // Sales tab KPIs + charts
    biTotalRevenue: "Total Revenue",
    biCollectionRate: "Collection Rate",
    biOutstanding: "Outstanding Amount",
    biTopClient: "Top Client",
    salTopClients: "Top Clients by Revenue",
    salRevenueTrend: "Revenue Trend",
    salByCountry: "Revenue by Country",
    salRevPie: "New vs. Recurring Revenue",
    salCollRate: "Collection Rate Histogram",

    // Shared filter labels
    biYearRange: "Year Range",
    biQuarters: "Quarters",
    biInvStatuses: "Invoice Statuses",
    biCostCenters: "Cost Centers",
    biCountries: "Countries",
    biCustType: "Customer Type",
    biCustAll: "All",
    biCustRecurring: "Recurring only",
    biCustNew: "New only",
    biProjectSizes: "Project Sizes",
    biMinProjects: "Min. Projects",
    biMinValue: "Min. Project Value (€)",
    biTeamsList: "Teams",
    biMonths: "Months",
    biMinTeamSize: "Min. Team Size",
    biMinMaterial: "Min. Material (€)",
    biTopNProjects: "Top-N Projects",
    biTopNSuppliers: "Top-N Suppliers",
    biProcAgg: "Procurement Aggregation",
    biMinRevenue: "Min. Revenue (€)",
    biTopNClients: "Top-N Clients",
    biSortMetric: "Sort by",

    erMode: "Relationship mode",
    erFilterAll: "All",
    erFilterDeclared: "Declared FKs only",
    erFilterDataValidated: "Data-validated",
    erFilterNameMatch: "Inferred (name match)",
    erFilterFuzzyPattern: "Inferred (fuzzy pattern)",
    erRowLimit: "Rows",
    erReload: "Reload",
    erDownload: "Download HTML",
    erDownloadTooltip: "Download self-contained HTML with rows embedded",
    erRowsLoaded: "rows loaded",
    downloadSvg: "Download SVG",
    downloadPng: "Download PNG",
    close: "Close",

    // GraphCarousel slide descriptions
    carouselDescriptions: [
      `### Process Graphs
#### 1. Heuristics Miner

Heuristics Miner is a process discovery technique used in process mining to extract a model from event logs. It focuses on finding frequent patterns and dependencies between activities, even when real-life processes are noisy or incomplete.

#### 2. DFG (Directly-Follows Graph)

A Directly-Follows Graph shows which activity directly follows another in an event log. It is a simple and visual representation of process flows, where nodes represent activities and arrows show the order in which they occur. It helps in the exploratory analysis of processes.

#### 3. Process Tree

A Process Tree is a hierarchical model that represents a process using structured operators like sequence, choice, parallel, or loop. It is easy to interpret and always describes a sound and well-formed process.

#### 4. BPMN (Business Process Model and Notation)

BPMN is a standard visual modeling language used to represent business processes. It uses flowchart-like symbols (activities, gateways, events) to create a clear and shared understanding of how a process works.`,

      `### Average Waiting Time per Activity
#### Description:
This bar chart presents the average waiting time for each activity across all process cases. It highlights which stages in the process tend to experience the longest delays before moving forward.

#### Insights:

- Activities such as "Angebot erstellen" and "Rechnung bezahlt" have the highest average waiting times.

- These steps represent critical bottlenecks that contribute most to process inefficiency.

- Delays here may be due to manual approvals, resource allocation issues, or coordination between departments.

- Addressing these bottlenecks will have a high impact on reducing total process time.`,

      `### Waiting Time vs Case Throughput (Scatter Plot)
#### Description:
This scatter plot compares average waiting time per case (x-axis) with total case throughput time (y-axis). Each dot represents a single process case.

#### Insights:

- A clear upward trend indicates that longer waiting times strongly correlate with longer total case durations.

- This means that idle time, rather than the work itself, is the main contributor to slow process completion.

- The correlation confirms that improving response times and reducing delays between activities can dramatically shorten end-to-end process time.

- Efforts to optimize activity handovers and approvals will have the highest return on performance improvement.`,

      `### Distribution of Waiting Times (Days) Across Activities
#### Description:
This histogram shows the overall spread of waiting times between activities in the business process. Each bar represents how many activities experienced a specific range of waiting days.

#### Insights:

- The majority of activities have relatively short waiting times.

- However, a noticeable tail extends toward very high waiting durations, indicating significant delays in some cases.

- These outliers suggest bottlenecks or idle periods in certain process steps.

- Reducing these long waits can substantially improve total process performance.`,

      `### Top 10 Most Frequent Transitions
#### Description:
This horizontal bar chart displays the ten most common transitions between activities, showing which paths occur most frequently in the process flow.

#### Insights:

- The most frequent transitions represent the core operational path of the process.

- Less frequent transitions may reflect exceptions, rework, or special handling cases.

- Identifying and analyzing low-frequency transitions helps to detect process deviations and standardize execution.

- Understanding these transitions can also guide automation or simplification efforts.`,

      `### Case Throughput Time Distribution

#### Description:
This histogram illustrates the distribution of total case durations — how long each project or process instance takes from start to finish.

#### Insights:

- Most cases complete in a relatively short time (around a month), but some take much longer — up to several years.

- The large difference between median and maximum duration suggests high process variability.

- Long-duration cases are likely caused by extended waiting periods or repeated rework.

- Investigating these outlier cases can reveal structural inefficiencies and improvement opportunities.`,
    ],
  },
};
