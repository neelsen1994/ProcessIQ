import React, { useEffect, useState, useMemo } from "react";
import {
  Alert, Box, Card, CardContent, CircularProgress, Grid, Paper, Typography,
} from "@mui/material";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import { PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX, CUR_YEAR } from "./biUtils";

const BIMaterialTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [projects, setProjects]     = useState([]);
  const [procurement, setProcurement] = useState([]);
  const [suppliers, setSuppliers]   = useState([]);
  const [ratio, setRatio]           = useState([]);
  const [loading, setLoading]       = useState(true);
  const [error, setError]           = useState("");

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
          material_cost:    +(r.material_cost    || 0),
          total_revenue:    +(r.total_revenue    || 0),
          estimated_labor:  +(r.estimated_labor  || 0),
          material_pct:     +(r.material_pct     || 0),
        }));
        const prData = (pr.data || []).map((r) => ({
          ...r,
          total_amount:   +(r.total_amount   || 0),
          paid_amount:    +(r.paid_amount    || 0),
          outstanding:    +(r.outstanding    || 0),
          invoice_count:  +(r.invoice_count  || 0),
        }));
        const suData = (su.data || []).map((r) => ({
          ...r,
          total_invoiced:     +(r.total_invoiced     || 0),
          total_paid:         +(r.total_paid         || 0),
          outstanding_amount: +(r.outstanding_amount || 0),
          invoice_count:      +(r.invoice_count      || 0),
        }));
        const raData = (ra.data || []).map((r) => ({
          ...r,
          total_material:   +(r.total_material   || 0),
          total_revenue:    +(r.total_revenue    || 0),
          estimated_labor:  +(r.estimated_labor  || 0),
          material_pct:     +(r.material_pct     || 0),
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

  const { yearRange, minMaterial, topNProjects, topNSuppliers, procAgg } = filters;

  const fProjects = useMemo(
    () => projects.filter((r) => r.material_cost >= minMaterial),
    [projects, minMaterial]
  );
  const fProcurement = useMemo(
    () => procurement.filter((r) => r.year >= yearRange[0] && r.year <= yearRange[1]),
    [procurement, yearRange]
  );
  const fRatio = useMemo(
    () => ratio.filter((r) => r.year >= yearRange[0] && r.year <= yearRange[1]),
    [ratio, yearRange]
  );

  const kpis = useMemo(() => {
    const totalMat = fProjects.reduce((s, r) => s + r.material_cost, 0);
    const totalRev = fProjects.reduce((s, r) => s + r.total_revenue, 0);
    const validPct = fProjects.filter((r) => r.total_revenue > 0);
    const avgPct   = validPct.length
      ? (validPct.reduce((s, r) => s + r.material_pct, 0) / validPct.length).toFixed(1)
      : null;
    const topSupp  = suppliers.length
      ? suppliers.reduce((a, b) => a.total_invoiced > b.total_invoiced ? a : b, suppliers[0])
      : null;

    return [
      { label: t("biTotalMaterial"),    value: fmtEur(totalMat) },
      { label: t("biTotalRevenue"),     value: fmtEur(totalRev) },
      { label: t("biAvgMaterialRatio"), value: avgPct != null ? `${avgPct}%` : "—" },
      { label: t("biTopSupplier"),      value: topSupp ? String(topSupp.supplier_id || "—") : "—" },
    ];
  }, [fProjects, suppliers, t]);

  const charts = useMemo(() => {
    const empty = { data: [{ type: "bar", x: ["—"], y: [0] }], layout: { ...LAYOUT_BASE } };

    // 1. Material consumption horizontal bar (top N projects, stacked)
    const topProj = [...fProjects]
      .sort((a, b) => b.material_cost - a.material_cost)
      .slice(0, topNProjects);
    const projLabels = topProj.map((r) =>
      r.customer_name ? `${r.project_id} — ${r.customer_name}` : String(r.project_id)
    );
    const consumption = topProj.length > 0
      ? {
          data: [
            {
              type: "bar", orientation: "h", name: "Material Cost",
              x: topProj.map((r) => r.material_cost), y: projLabels,
              marker: { color: "#E63946" },
            },
            {
              type: "bar", orientation: "h", name: "Est. Labor",
              x: topProj.map((r) => r.estimated_labor), y: projLabels,
              marker: { color: "#2A9D8F" },
            },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matConsumption"), font: { size: 13 } },
            barmode: "stack",
            xaxis: { title: "€" },
            yaxis: { automargin: true, categoryorder: "total ascending" },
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
              type: "scatter", mode: "lines+markers", name: "Material %",
              x: sortedRatio.map((r) => r.year),
              y: sortedRatio.map((r) => r.material_pct),
              line: { color: "#F4A261", width: 3 }, yaxis: "y2",
            },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matYearlySplit"), font: { size: 13 } },
            barmode: "stack",
            yaxis:  { title: "€" },
            yaxis2: { title: "Material %", overlaying: "y", side: "right", range: [0, 100] },
            legend: { orientation: "h", y: -0.25 },
          },
        }
      : empty;

    // 3. Procurement timeline
    const getProcPeriod = (r) => {
      if (procAgg === "Monthly")   return `${r.year}-${String(r.month || 1).padStart(2, "0")}`;
      if (procAgg === "Quarterly") return `${r.year}-Q${r.quarter || 1}`;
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
    const procTotals  = procPeriods.map((p) => procMap[p].total);
    const procRolling = procTotals.map((_, i) => {
      const slice = procTotals.slice(Math.max(0, i - 2), i + 1);
      return +(slice.reduce((s, v) => s + v, 0) / slice.length).toFixed(0);
    });
    const procurement_ = procPeriods.length > 0
      ? {
          data: [
            {
              type: "bar", name: "Procurement (€)",
              x: procPeriods, y: procTotals,
              marker: { color: "#457B9D", opacity: 0.75 },
            },
            {
              type: "scatter", mode: "lines+markers", name: "3-period avg",
              x: procPeriods, y: procRolling,
              line: { color: "#E63946", width: 2.5 },
            },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matProcurement"), font: { size: 13 } },
            xaxis: { tickangle: -45 },
            yaxis: { title: "€" },
            legend: { orientation: "h", y: -0.3 },
          },
        }
      : empty;

    // 4. Top suppliers stacked bar (paid vs outstanding)
    const topSupp = [...suppliers]
      .sort((a, b) => b.total_invoiced - a.total_invoiced)
      .slice(0, topNSuppliers);
    const suppChart = topSupp.length > 0
      ? {
          data: [
            {
              type: "bar", orientation: "h", name: "Paid (€)",
              x: topSupp.map((r) => r.total_paid),
              y: topSupp.map((r) => String(r.supplier_id)),
              marker: { color: "#2A9D8F" },
            },
            {
              type: "bar", orientation: "h", name: "Outstanding (€)",
              x: topSupp.map((r) => r.outstanding_amount),
              y: topSupp.map((r) => String(r.supplier_id)),
              marker: { color: "#E63946" },
            },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matSuppliers"), font: { size: 13 } },
            barmode: "stack",
            xaxis: { title: "€" },
            yaxis: { automargin: true, categoryorder: "total ascending" },
            legend: { orientation: "h", y: -0.25 },
            margin: { l: 120, r: 20, t: 40, b: 60 },
          },
        }
      : empty;

    // 5. Material % histogram — native Plotly histogram with shapes-based median line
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
            xaxis: { title: "Material % of Revenue" },
            yaxis: { title: "Projects" },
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

    // 6. Scatter: material cost vs total revenue, bubble size = material_cost, colour = material_pct
    const scatterProj = fProjects.filter((r) => r.total_revenue > 0);
    const medScatterPct = scatterProj.length
      ? [...scatterProj.map((r) => r.material_pct)].sort((a, b) => a - b)[Math.floor(scatterProj.length / 2)]
      : null;
    const perProjScatter = scatterProj.length > 0
      ? {
          data: [{
            type: "scatter",
            mode: "markers",
            x: scatterProj.map((r) => r.total_revenue),
            y: scatterProj.map((r) => r.material_pct),
            text: scatterProj.map((r) =>
              r.customer_name ? `${r.project_id} — ${r.customer_name}` : String(r.project_id)
            ),
            hovertemplate: "%{text}<br>Revenue: €%{x:,.0f}<br>Material %: %{y:.1f}%<br>Material: €%{customdata:,.0f}<extra></extra>",
            customdata: scatterProj.map((r) => r.material_cost),
            marker: {
              size: scatterProj.map((r) => Math.max(6, Math.sqrt(r.material_cost / 80))),
              color: scatterProj.map((r) => r.material_pct),
              colorscale: "Turbo",
              showscale: true,
              colorbar: { title: "Material %", thickness: 12, len: 0.6, x: 1.02 },
              opacity: 0.75,
            },
          }],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("matScatter"), font: { size: 13 } },
            xaxis: { title: "Total Revenue (€)" },
            yaxis: { title: "Material % of Revenue" },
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
  }, [fProjects, fRatio, fProcurement, suppliers, topNProjects, topNSuppliers, procAgg, t]);

  if (loading) return (
    <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
      <CircularProgress />
    </Box>
  );

  return (
    <Box sx={{ p: 1 }}>
      {error && <Alert severity="warning" sx={{ mb: 1 }}>{error}</Alert>}

      <Grid container spacing={1} sx={{ mb: 2 }}>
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
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.procurement.data} layout={charts.procurement.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.suppChart.data} layout={charts.suppChart.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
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
    </Box>
  );
};

export default BIMaterialTab;
