import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, Checkbox, CircularProgress, FormControlLabel,
  Grid, Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import { PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX, CUR_YEAR } from "./biUtils";

const BIMaterialTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [projects, setProjects]       = useState([]);
  const [procurement, setProcurement] = useState([]);
  const [suppliers, setSuppliers]     = useState([]);
  const [ratio, setRatio]             = useState([]);
  const [loading, setLoading]         = useState(true);
  const [error, setError]             = useState("");
  const [showOpenOnly, setShowOpenOnly] = useState(false);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      biServiceApi.get("/material/projects"),
      biServiceApi.get("/material/procurement"),
      biServiceApi.get("/material/suppliers"),
      biServiceApi.get("/material/ratio-by-year"),
    ])
      .then(([pj, pr, su, ra]) => {
        const pjData = (pj.data || []).map((r) => ({
          ...r,
          material_cost:   +(r.material_cost   || 0),
          total_revenue:   +(r.total_revenue   || 0),
          estimated_labor: +(r.estimated_labor || 0),
          material_pct:    +(r.material_pct    || 0),
          last_year:       r.last_year  != null ? +r.last_year  : null,
          first_year:      r.first_year != null ? +r.first_year : null,
        }));
        const prData = (pr.data || []).map((r) => ({
          ...r,
          total_amount:  +(r.total_amount  || 0),
          paid_amount:   +(r.paid_amount   || 0),
          outstanding:   +(r.outstanding   || 0),
          invoice_count: +(r.invoice_count || 0),
        }));
        const suData = (su.data || []).map((r) => {
          const lastDate = r.last_invoice_date ? new Date(r.last_invoice_date) : null;
          return {
            ...r,
            supplier_id:        String(r.supplier_id || ""),
            total_invoiced:     +(r.total_invoiced     || 0),
            total_paid:         +(r.total_paid         || 0),
            outstanding_amount: +(r.outstanding_amount || 0),
            invoice_count:      +(r.invoice_count      || 0),
            last_year:          lastDate && !isNaN(lastDate) ? lastDate.getFullYear() : null,
          };
        });
        const raData = (ra.data || []).map((r) => ({
          ...r,
          total_material:  +(r.total_material  || 0),
          total_revenue:   +(r.total_revenue   || 0),
          estimated_labor: +(r.estimated_labor || 0),
          material_pct:    +(r.material_pct    || 0),
        }));
        setProjects(pjData);
        setProcurement(prData);
        setSuppliers(suData);
        setRatio(raData);

        const years = prData.map((r) => r.year).filter(Boolean);
        onOptionsReady({
          yearMin: years.length ? Math.min(...years) : 2010,
          yearMax: years.length ? Math.max(...years) : CUR_YEAR,
        });
      })
      .catch(() => setError("BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, minMaterial, topNProjects, topNSuppliers, procAgg,
          matChartMode = "Gestapelt", matSortBy = "Materialkosten", scatterYAxis = "material_pct",
          procMetric = "Gesamtbetrag", procShowRolling = true,
          supplierSortBy = "Gesamtrechnung", supplierChartType = "Gestapelt" } = filters;

  const fProjects = useMemo(
    () => projects.filter((r) =>
      r.material_cost >= minMaterial &&
      (r.last_year == null || (r.last_year >= yearRange[0] && r.last_year <= yearRange[1]))
    ),
    [projects, minMaterial, yearRange]
  );
  const fProcurement = useMemo(
    () => procurement.filter((r) => r.year >= yearRange[0] && r.year <= yearRange[1]),
    [procurement, yearRange]
  );
  const fRatio = useMemo(
    () => ratio.filter((r) => r.year >= yearRange[0] && r.year <= yearRange[1]),
    [ratio, yearRange]
  );
  const fSuppliers = useMemo(
    () => suppliers.filter((r) =>
      r.last_year == null || (r.last_year >= yearRange[0] && r.last_year <= yearRange[1])
    ),
    [suppliers, yearRange]
  );

  const kpis = useMemo(() => {
    const totalMat = fProjects.reduce((s, r) => s + r.material_cost, 0);
    const totalRev = fProjects.reduce((s, r) => s + r.total_revenue, 0);
    const validPct = fProjects.filter((r) => r.total_revenue > 0);
    const avgPct   = validPct.length
      ? (validPct.reduce((s, r) => s + r.material_pct, 0) / validPct.length).toFixed(1)
      : null;
    const topSupp  = fSuppliers.length
      ? fSuppliers.reduce((a, b) => a.total_invoiced > b.total_invoiced ? a : b, fSuppliers[0])
      : null;

    return [
      { label: t("biTotalMaterial"),        value: fmtEur(totalMat) },
      { label: t("biTotalRevenue"),         value: fmtEur(totalRev) },
      { label: "Ø Materialanteil",          value: avgPct != null ? `${avgPct}%` : "—" },
      { label: "Projekte mit Material",     value: String(fProjects.length) },
    ];
  }, [fProjects, fSuppliers, t]);

  const charts = useMemo(() => {
    const empty = { data: [{ type: "bar", x: ["—"], y: [0] }], layout: { ...LAYOUT_BASE } };

    // 1. Material consumption horizontal bar (top N projects, configurable mode + sort)
    const sortKeyMap = { "Materialkosten": "material_cost", "Umsatz": "total_revenue", "Materialanteil": "material_pct" };
    const sortKey = sortKeyMap[matSortBy] || "material_cost";
    const topProj = [...fProjects]
      .sort((a, b) => b[sortKey] - a[sortKey])
      .slice(0, topNProjects);
    const projLabels = topProj.map((r) =>
      r.customer_name ? `${r.project_id} — ${r.customer_name}` : String(r.project_id)
    );
    const sortedTopProj = [...topProj].sort((a, b) => a[sortKey] - b[sortKey]);
    const sortedProjLabels = sortedTopProj.map((r) =>
      r.customer_name ? `${r.project_id} — ${r.customer_name}` : String(r.project_id)
    );
    const consumptionData = matChartMode === "Nur Material"
      ? [{
          type: "bar", orientation: "h", name: "Materialkosten",
          x: sortedTopProj.map((r) => r.material_cost), y: sortedProjLabels,
          marker: { color: "#E63946" },
        }]
      : [
          { type: "bar", orientation: "h", name: "Materialkosten",
            x: sortedTopProj.map((r) => r.material_cost), y: sortedProjLabels,
            marker: { color: "#E63946" } },
          { type: "bar", orientation: "h", name: "Arbeitskosten (gesch.)",
            x: sortedTopProj.map((r) => r.estimated_labor), y: sortedProjLabels,
            marker: { color: "#2A9D8F" } },
        ];
    const consumption = topProj.length > 0
      ? {
          data: consumptionData,
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matConsumption"), font: { size: 13 } },
            barmode: "stack",
            xaxis: { title: { text: "Kosten (€)", standoff: 8 }, automargin: true },
            yaxis: { title: { text: "Projekt", standoff: 8 }, automargin: true, categoryorder: "total ascending" },
            legend: { orientation: "h", y: -0.25 },
            margin: { l: 160, r: 20, t: 40, b: 60 },
          },
        }
      : empty;

    // 2. Material vs Labor split by year (dual-axis combo)
    const sortedRatio = [...fRatio].sort((a, b) => a.year - b.year);
    const yearlySplit = sortedRatio.length > 0
      ? {
          data: [
            {
              type: "bar", name: "Material Cost (€)",
              x: sortedRatio.map((r) => r.year),
              y: sortedRatio.map((r) => r.total_material),
              marker: { color: "#E63946" }, yaxis: "y",
            },
            {
              type: "bar", name: "Est. Labor (€)",
              x: sortedRatio.map((r) => r.year),
              y: sortedRatio.map((r) => r.estimated_labor),
              marker: { color: "#2A9D8F" }, yaxis: "y",
            },
            {
              type: "scatter", mode: "lines+markers", name: "Material Cost Share (%)",
              x: sortedRatio.map((r) => r.year),
              y: sortedRatio.map((r) => r.material_pct),
              line: { color: "#F4A261", width: 3 }, yaxis: "y2",
            },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matYearlySplit"), font: { size: 13 } },
            barmode: "stack",
            xaxis:  { title: { text: "Jahr" } },
            yaxis:  { title: { text: "€", standoff: 8 } },
            yaxis2: { title: { text: "Materialanteil (%)", standoff: 8 }, overlaying: "y", side: "right", range: [0, 100] },
            legend: { orientation: "h", y: -0.25 },
          },
        }
      : empty;

    // 3. Procurement timeline
    const getProcPeriod = (r) => {
      if (procAgg === "By invoice month")   return `${r.year}-${String(r.month || 1).padStart(2, "0")}`;
      if (procAgg === "By invoice quarter") return `${r.year}-Q${r.quarter || 1}`;
      return String(r.year);
    };
    const procMap = fProcurement.reduce((acc, r) => {
      const p = getProcPeriod(r);
      if (!acc[p]) acc[p] = { total: 0, cnt: 0 };
      acc[p].total += r.total_amount;
      acc[p].cnt   += r.invoice_count;
      return acc;
    }, {});
    const procPeriods = Object.keys(procMap).sort();
    const showAmounts = procMetric === "Gesamtbetrag";
    const procYVals   = procPeriods.map((p) => showAmounts ? procMap[p].total : procMap[p].cnt);
    const procRolling = procYVals.map((_, i) => {
      const slice = procYVals.slice(Math.max(0, i - 2), i + 1);
      return +(slice.reduce((s, v) => s + v, 0) / slice.length).toFixed(0);
    });
    const procBarName  = showAmounts ? "Beschaffung (€)" : "Anzahl Rechnungen";
    const procYLabel   = showAmounts ? "Betrag (€)" : "Anzahl";
    const procData = [
      { type: "bar", name: procBarName, x: procPeriods, y: procYVals, marker: { color: "#457B9D", opacity: 0.75 } },
      ...(procShowRolling && procPeriods.length >= 3 ? [{
        type: "scatter", mode: "lines+markers", name: "3-Perioden-Ø",
        x: procPeriods, y: procRolling, line: { color: "#E63946", width: 2.5 },
      }] : []),
    ];
    const procurement_ = procPeriods.length > 0
      ? {
          data: procData,
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matProcurement"), font: { size: 13 } },
            xaxis: { title: { text: "Zeitraum", standoff: 12 }, tickangle: -45, automargin: true },
            yaxis: { title: { text: procYLabel, standoff: 8 }, tickformat: showAmounts ? ",.0f" : ",.0f" },
            legend: { orientation: "h", y: -0.3 },
            margin: { ...LAYOUT_BASE.margin, b: 80 },
          },
        }
      : empty;

    // 4. Top suppliers — configurable sort + chart type
    const suppSortCol = { "Gesamtrechnung": "total_invoiced", "Anzahl Rechnungen": "invoice_count", "Ausstehend": "outstanding_amount" }[supplierSortBy] || "total_invoiced";
    const suppPool = showOpenOnly ? fSuppliers.filter((r) => r.outstanding_amount > 0) : fSuppliers;
    const topSupp  = [...suppPool].sort((a, b) => b[suppSortCol] - a[suppSortCol]).slice(0, topNSuppliers);
    const suppEmpty = showOpenOnly && topSupp.length === 0;
    const allPaid   = !suppEmpty && topSupp.length > 0 && topSupp.every((r) => r.outstanding_amount === 0);
    const titleSuffix = showOpenOnly ? " (nur mit offenen Posten)" : "";

    const suppChart = suppEmpty
      ? { data: [], layout: { ...LAYOUT_BASE }, empty: true, allPaid: false }
      : topSupp.length > 0
        ? supplierChartType === "Treemap"
          ? {
              data: [{
                type: "treemap",
                labels: topSupp.map((r) => String(r.supplier_id)),
                parents: topSupp.map(() => ""),
                values: topSupp.map((r) => r[suppSortCol]),
                textinfo: "label+value+percent root",
              }],
              layout: {
                ...LAYOUT_BASE,
                title: { text: `${t("matSuppliers")}${titleSuffix}`, font: { size: 13 } },
                margin: { t: 40, l: 0, r: 0, b: 0 },
              },
              empty: false, allPaid: false,
            }
          : {
              data: [
                { type: "bar", orientation: "h", name: "Bezahlt (€)",
                  x: topSupp.map((r) => r.total_paid), y: topSupp.map((r) => r.supplier_id),
                  marker: { color: "#2A9D8F" } },
                { type: "bar", orientation: "h", name: "Ausstehend (€)",
                  x: topSupp.map((r) => r.outstanding_amount), y: topSupp.map((r) => r.supplier_id),
                  marker: { color: "#E63946" } },
              ],
              layout: {
                ...LAYOUT_BASE,
                title: { text: `${t("matSuppliers")}${titleSuffix}`, font: { size: 13 } },
                barmode: "stack",
                xaxis: { title: { text: "Betrag (€)", standoff: 8 }, tickformat: ",.2f", automargin: true },
                yaxis: { type: "category", title: { text: "Lieferanten-ID", standoff: 8 }, automargin: true, categoryorder: "total ascending" },
                legend: { orientation: "h", y: -0.25 },
                margin: { l: 120, r: 20, t: 40, b: 60 },
              },
              empty: false, allPaid,
            }
        : { ...empty, empty: false, allPaid: false };

    // 5. Material Cost Share histogram — native Plotly histogram with shapes-based median line
    const validPct = fProjects.filter((r) => r.material_pct > 0 && r.material_pct <= 200);
    const medianPct = validPct.length
      ? [...validPct.map((r) => r.material_pct)].sort((a, b) => a - b)[Math.floor(validPct.length / 2)]
      : null;
    const pctDist = validPct.length > 0
      ? {
          data: [{
            type: "histogram",
            x: validPct.map((r) => r.material_pct),
            nbinsx: 20,
            name: "Projects",
            marker: { color: "#457B9D" },
          }],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matPctDist"), font: { size: 13 } },
            xaxis: { title: { text: "Materialanteil (%)" } },
            yaxis: { title: { text: "Projekte", standoff: 8 } },
            showlegend: false,
            shapes: medianPct != null ? [{
              type: "line", x0: medianPct, x1: medianPct, y0: 0, y1: 1, yref: "paper",
              line: { dash: "dash", color: "#E63946", width: 1.5 },
            }] : [],
            annotations: medianPct != null ? [{
              x: medianPct, y: 1, yref: "paper",
              text: `Median ${medianPct.toFixed(1)}%`,
              showarrow: false, yanchor: "bottom", font: { size: 10 },
            }] : [],
          },
        }
      : empty;

    // 6. Scatter: configurable Y-axis (scatterYAxis filter)
    const scatterProj = fProjects.filter((r) => r.total_revenue > 0);
    const scatterYLabelMap = {
      material_pct: "Materialanteil (%)",
      estimated_labor: "Arbeitskosten (€)",
      total_revenue: "Gesamtumsatz (€)",
    };
    const scatterYField = scatterYAxis || "material_pct";
    const scatterYLabel = scatterYLabelMap[scatterYField] || scatterYField;
    const medScatterPct = scatterProj.length && scatterYField === "material_pct"
      ? [...scatterProj.map((r) => r.material_pct)].sort((a, b) => a - b)[Math.floor(scatterProj.length / 2)]
      : null;
    const perProjScatter = scatterProj.length > 0
      ? {
          data: [{
            type: "scatter",
            mode: "markers",
            x: scatterProj.map((r) => r.total_revenue),
            y: scatterProj.map((r) => r[scatterYField]),
            text: scatterProj.map((r) =>
              r.customer_name ? `${r.project_id} — ${r.customer_name}` : String(r.project_id)
            ),
            hovertemplate: `%{text}<br>Umsatz: €%{x:,.0f}<br>${scatterYLabel}: %{y:.1f}<br>Material: €%{customdata:,.0f}<extra></extra>`,
            customdata: scatterProj.map((r) => r.material_cost),
            marker: {
              size: scatterProj.map((r) => Math.max(6, Math.sqrt(r.material_cost / 80))),
              color: scatterProj.map((r) => r.material_pct),
              colorscale: "Turbo",
              showscale: true,
              colorbar: { title: { text: "Materialanteil (%)" }, thickness: 12, len: 0.6, x: 1.02 },
              opacity: 0.75,
            },
          }],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matScatter"), font: { size: 13 } },
            xaxis: { title: { text: "Gesamtumsatz (€)", standoff: 8 }, automargin: true },
            yaxis: { title: { text: scatterYLabel, standoff: 8 }, automargin: true },
            margin: { ...LAYOUT_BASE.margin, r: 80 },
            shapes: medScatterPct != null ? [{
              type: "line", x0: 0, x1: 1, xref: "paper",
              y0: medScatterPct, y1: medScatterPct,
              line: { dash: "dash", color: "gray", width: 1.5 },
            }] : [],
            annotations: medScatterPct != null ? [{
              x: 1, xref: "paper", y: medScatterPct,
              text: `Median ${medScatterPct.toFixed(1)}%`,
              showarrow: false, xanchor: "right", font: { size: 10, color: "gray" },
            }] : [],
          },
        }
      : empty;

    return { consumption, yearlySplit, procurement: procurement_, suppChart, pctDist, perProjScatter };
  }, [fProjects, fRatio, fProcurement, fSuppliers, topNProjects, topNSuppliers, procAgg, showOpenOnly,
      matChartMode, matSortBy, scatterYAxis, procMetric, procShowRolling, supplierSortBy, supplierChartType, t]);

  if (loading) return (
    <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
      <CircularProgress />
    </Box>
  );

  return (
    <Box sx={{ p: 1 }}>
      {error && <Alert severity="warning" sx={{ mb: 1 }}>{error}</Alert>}

      <Grid container spacing={1} sx={{ mb: 1 }}>
        {kpis.map((k) => (
          <Grid key={k.label} size={{ xs: 6, sm: 3 }}>
            <Card variant="outlined" sx={KPI_CARD_SX}>
              <CardContent sx={KPI_CONTENT_SX}>
                <Typography variant="caption" color="textSecondary" align="center">{k.label}</Typography>
                <Typography variant="h6" align="center" fontWeight="bold">{k.value}</Typography>
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>

      {fSuppliers.length > 0 && (
        <Accordion disableGutters elevation={0} sx={{ mb: 1, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
          <AccordionSummary expandIcon={<ExpandMoreIcon />}>
            <Typography variant="subtitle2">📦 Lieferanten-KPIs</Typography>
          </AccordionSummary>
          <AccordionDetails>
            <Grid container spacing={1}>
              {[
                { label: "Aktive Lieferanten", value: String(fSuppliers.length) },
                { label: "Gesamtbeschaffung", value: fmtEur(fSuppliers.reduce((s, r) => s + r.total_invoiced, 0)) },
                { label: "Offene Verbindlichkeiten", value: fmtEur(fSuppliers.reduce((s, r) => s + r.outstanding_amount, 0)) },
              ].map((k) => (
                <Grid key={k.label} size={{ xs: 12, sm: 4 }}>
                  <Card variant="outlined" sx={KPI_CARD_SX}>
                    <CardContent sx={KPI_CONTENT_SX}>
                      <Typography variant="caption" color="textSecondary" align="center">{k.label}</Typography>
                      <Typography variant="h6" align="center" fontWeight="bold">{k.value}</Typography>
                    </CardContent>
                  </Card>
                </Grid>
              ))}
            </Grid>
          </AccordionDetails>
        </Accordion>
      )}

      <Grid container spacing={1}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 340 }}>
            <Plot data={charts.consumption.data} layout={charts.consumption.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 340 }}>
            <Plot data={charts.yearlySplit.data} layout={charts.yearlySplit.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
          <Typography variant="caption" color="textSecondary" sx={{ px: 1, display: "block", mt: 0.5 }}>
            Material Cost Share = material_cost / invoiced_revenue × 100. Revenue uses final invoices only (Reiter & Vogt Bau rule).
          </Typography>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.procurement.data} layout={charts.procurement.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300, display: "flex", flexDirection: "column" }}>
            <Box sx={{ display: "flex", justifyContent: "flex-end", flexShrink: 0 }}>
              <FormControlLabel
                control={
                  <Checkbox
                    size="small"
                    checked={showOpenOnly}
                    onChange={(e) => setShowOpenOnly(e.target.checked)}
                  />
                }
                label={<Typography variant="caption">Open outstanding only</Typography>}
                sx={{ m: 0 }}
              />
            </Box>
            {charts.suppChart.empty
              ? (
                <Alert severity="info" sx={{ mt: 1 }}>
                  No suppliers with open outstanding amounts in the selected period.
                </Alert>
              ) : (
                <Box sx={{ flex: 1, minHeight: 0, position: "relative" }}>
                  <Plot data={charts.suppChart.data} layout={charts.suppChart.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                  {charts.suppChart.allPaid && (
                    <Typography variant="caption" color="textSecondary" sx={{ display: "block", px: 1 }}>
                      All top suppliers are fully paid — no outstanding amounts.
                    </Typography>
                  )}
                </Box>
              )
            }
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.perProjScatter.data} layout={charts.perProjScatter.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.pctDist.data} layout={charts.pctDist.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      <Accordion disableGutters elevation={0} sx={{ mt: 2, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography variant="subtitle2">📋 Projektmaterial-Tabelle</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 0 }}>
          <TableContainer sx={{ maxHeight: 380 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {["Projekt-ID", "Kunde", "Rechnungen", "Erstes Jahr", "Letztes Jahr", "Materialkosten", "Umsatz", "Arbeitskosten (gesch.)", "Materialanteil"].map((h) => (
                    <TableCell key={h} sx={{ fontWeight: 700, whiteSpace: "nowrap" }}>{h}</TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {[...fProjects].sort((a, b) => b.material_cost - a.material_cost).map((r, i) => (
                  <TableRow key={i} hover>
                    <TableCell>{r.project_id}</TableCell>
                    <TableCell>{r.customer_name || "—"}</TableCell>
                    <TableCell>{r.invoice_count}</TableCell>
                    <TableCell>{r.first_year || "—"}</TableCell>
                    <TableCell>{r.last_year || "—"}</TableCell>
                    <TableCell>{fmtEur(r.material_cost)}</TableCell>
                    <TableCell>{fmtEur(r.total_revenue)}</TableCell>
                    <TableCell>{fmtEur(r.estimated_labor)}</TableCell>
                    <TableCell>{r.material_pct?.toFixed(1)}%</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
          <Typography variant="caption" sx={{ p: 1, display: "block", color: "text.secondary" }}>
            {fProjects.length.toLocaleString()} Projekte
          </Typography>
        </AccordionDetails>
      </Accordion>

      <Accordion disableGutters elevation={0} sx={{ mt: 1, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography variant="subtitle2">📋 Lieferantendaten-Tabelle</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 0 }}>
          <TableContainer sx={{ maxHeight: 380 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {["Lieferanten-ID", "Gesamt abgerechnet", "Bezahlt", "Ausstehend", "Anzahl Rechnungen", "Letztes Datum"].map((h) => (
                    <TableCell key={h} sx={{ fontWeight: 700, whiteSpace: "nowrap" }}>{h}</TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {[...fSuppliers].sort((a, b) => b.total_invoiced - a.total_invoiced).map((r, i) => (
                  <TableRow key={i} hover>
                    <TableCell>{r.supplier_id}</TableCell>
                    <TableCell>{fmtEur(r.total_invoiced)}</TableCell>
                    <TableCell>{fmtEur(r.total_paid)}</TableCell>
                    <TableCell>{fmtEur(r.outstanding_amount)}</TableCell>
                    <TableCell>{r.invoice_count}</TableCell>
                    <TableCell>{r.last_invoice_date ? String(r.last_invoice_date).slice(0, 10) : "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
          <Typography variant="caption" sx={{ p: 1, display: "block", color: "text.secondary" }}>
            {fSuppliers.length.toLocaleString()} Lieferanten
          </Typography>
        </AccordionDetails>
      </Accordion>
    </Box>
  );
};

export default BIMaterialTab;
