import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Grid, MenuItem,
  Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../../plot";
import { biClientBApi } from "../../../api";
import {
  PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX,
} from "../biUtils";

const STATUS_COLORS = {
  PAID: "#4caf50", OVERDUE: "#f44336", DUE_SOON: "#ff9800", OPEN: "#2196f3",
};

const rolling = (arr, window) => {
  const out = new Array(arr.length).fill(null);
  for (let i = 0; i < arr.length; i++) {
    if (i + 1 < window) continue;
    let sum = 0;
    for (let j = i + 1 - window; j <= i; j++) sum += arr[j] || 0;
    out[i] = +(sum / window).toFixed(2);
  }
  return out;
};

const BICBFinanceTab = ({ filters, onOptionsReady }) => {
  const [invoices,    setInvoices]    = useState([]);
  const [labour,      setLabour]      = useState([]);
  const [liabilities, setLiabilities] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error,   setError]   = useState("");

  // Chart-mode toggles (matching the Streamlit page knobs)
  const [invMetric, setInvMetric] = useState("total_gross");   // total_gross | invoice_count | outstanding_sum
  const [invChart,  setInvChart]  = useState("stack");          // stack | group | line
  const [pieMetric, setPieMetric] = useState("invoice_count"); // invoice_count | total_gross

  useEffect(() => {
    setLoading(true);
    Promise.all([
      biClientBApi.get("/finance/invoices"),
      biClientBApi.get("/finance/labour"),
      biClientBApi.get("/finance/liabilities"),
    ])
      .then(([inv, lab, liab]) => {
        const invData  = inv.data  || [];
        const labData  = lab.data  || [];
        const liabData = liab.data || [];
        setInvoices(invData);
        setLabour(labData);
        setLiabilities(liabData);

        const statuses = [...new Set(invData.map((i) => i.status).filter(Boolean))];
        const allYears = [...invData, ...labData, ...liabData].map((r) => r.year).filter(Boolean);
        onOptionsReady({
          statuses,
          yearMin: allYears.length ? Math.min(...allYears) : 2010,
          yearMax: allYears.length ? Math.max(...allYears) : new Date().getFullYear(),
        });
      })
      .catch(() => setError("Ahrenfeld Bauservice BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, quarters, statuses: fStat, showCumulative } = filters;

  const inYearAndQuarter = (r) =>
    Number(r.year) >= yearRange[0] &&
    Number(r.year) <= yearRange[1] &&
    quarters.map(Number).includes(Number(r.quarter));

  const fInv = useMemo(
    () => invoices.filter((i) => inYearAndQuarter(i) && (fStat.length === 0 || fStat.includes(String(i.status)))),
    [invoices, yearRange, quarters, fStat] // eslint-disable-line react-hooks/exhaustive-deps
  );
  const fLab  = useMemo(() => labour.filter(inYearAndQuarter),      [labour,      yearRange, quarters]); // eslint-disable-line react-hooks/exhaustive-deps
  const fLiab = useMemo(() => liabilities.filter(inYearAndQuarter), [liabilities, yearRange, quarters]); // eslint-disable-line react-hooks/exhaustive-deps

  const kpis = useMemo(() => {
    const sum = (rows, k) => rows.reduce((s, r) => s + (r[k] || 0), 0);
    const totalGross  = sum(fInv,  "total_gross");
    const totalPaid   = sum(fInv,  "paid_sum");
    const totalOut    = sum(fInv,  "outstanding_sum");
    const totalLabour = sum(fLab,  "total_timecost");
    const nInvoices   = sum(fInv,  "invoice_count");
    const outPct = totalGross > 0 ? (totalOut / totalGross * 100).toFixed(1) : null;
    return [
      { label: "Total Invoiced (gross)", value: fmtEur(totalGross) },
      { label: "Total Paid",             value: fmtEur(totalPaid) },
      { label: "Outstanding",            value: fmtEur(totalOut),    sub: outPct ? `${outPct}%` : null },
      { label: "Labour Cost (CCR)",      value: fmtEur(totalLabour) },
      { label: "Invoice Count",          value: Math.round(nInvoices).toLocaleString() },
    ];
  }, [fInv, fLab]);

  const charts = useMemo(() => {
    const periodOf = (r) => `${r.year}-${String(r.month).padStart(2, "0")}`;

    // 1. Invoice aging by month & status
    const periods   = [...new Set(fInv.map(periodOf))].sort();
    const statusSet = [...new Set(fInv.map((i) => String(i.status)))].sort();
    const invAggData = statusSet.map((st) => {
      const colorMap = STATUS_COLORS[st] || "#888";
      const y = periods.map((p) =>
        fInv.filter((i) => periodOf(i) === p && String(i.status) === st)
            .reduce((s, i) => s + (i[invMetric] || 0), 0)
      );
      return invChart === "line"
        ? { type: "scatter", mode: "lines+markers", name: st, x: periods, y, marker: { color: colorMap } }
        : { type: "bar", name: st, x: periods, y, marker: { color: colorMap } };
    });
    // Optional cumulative outstanding overlay
    if (showCumulative && invChart !== "line") {
      let running = 0;
      const cum = periods.map((p) => {
        running += fInv.filter((i) => periodOf(i) === p)
                       .reduce((s, i) => s + (i.outstanding_sum || 0), 0);
        return running;
      });
      invAggData.push({
        type: "scatter", mode: "lines+markers", name: "Cumul. Outstanding",
        x: periods, y: cum, line: { color: "#000", dash: "dot" }, yaxis: "y2",
      });
    }
    const invAging = {
      data: invAggData.length > 0 ? invAggData : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Invoice Aging by Month & Status", font: { size: 13 } },
        barmode: invChart === "group" ? "group" : "stack",
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: invMetric === "invoice_count" ? "Anzahl" : "â‚¬", standoff: 8 } },
        ...(showCumulative && invChart !== "line"
          ? { yaxis2: { title: { text: "Kum. Ausstehend (â‚¬)", standoff: 8 }, overlaying: "y", side: "right" } }
          : {}),
        legend: { orientation: "h", y: -0.2 },
      },
    };

    // 2. Status pie
    const pieMap = fInv.reduce((acc, i) => {
      const k = String(i.status);
      acc[k] = (acc[k] || 0) + (i[pieMetric] || 0);
      return acc;
    }, {});
    const pieKeys = Object.keys(pieMap);
    const statusPie = {
      data: pieKeys.length > 0
        ? [{
            type: "pie",
            labels: pieKeys,
            values: pieKeys.map((k) => pieMap[k]),
            hole: 0.4,
            marker: { colors: pieKeys.map((k) => STATUS_COLORS[k] || "#888") },
            textinfo: "percent",
            textposition: "inside",
            insidetextorientation: "horizontal",
            automargin: true,
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Invoice Status Mix", font: { size: 13 } },
        showlegend: true,
        legend: { orientation: "h", y: -0.15, x: 0.5, xanchor: "center" },
        margin: { l: 20, r: 20, t: 40, b: 60 },
      },
    };

    // 3. Avg days overdue trend (dual axis)
    const overdueRows = fInv.filter((i) => String(i.status) === "OVERDUE");
    const ovPeriods   = [...new Set(overdueRows.map(periodOf))].sort();
    const avgDays = ovPeriods.map((p) => {
      const rows = overdueRows.filter((r) => periodOf(r) === p);
      const n = rows.length;
      return n > 0 ? +(rows.reduce((s, r) => s + (r.avg_days_overdue || 0), 0) / n).toFixed(1) : 0;
    });
    const ovGross = ovPeriods.map((p) =>
      overdueRows.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.total_gross || 0), 0)
    );
    const overdueTrend = {
      data: ovPeriods.length > 0
        ? [
            { type: "bar", name: "Overdue Gross (â‚¬)", x: ovPeriods, y: ovGross,
              marker: { color: "#f44336" }, opacity: 0.6, yaxis: "y2" },
            { type: "scatter", mode: "lines+markers", name: "Avg Days Overdue",
              x: ovPeriods, y: avgDays, line: { color: "#000" }, yaxis: "y" },
          ]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Avg Days Overdue Trend", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis:  { title: { text: "Ã˜ Tage", standoff: 8 } },
        yaxis2: { title: { text: "Brutto (â‚¬)", standoff: 8 }, overlaying: "y", side: "right" },
        legend: { orientation: "h", y: -0.2 },
      },
    };

    // 4. Labour cost trend
    const labPeriods = [...new Set(fLab.map(periodOf))].sort();
    const labCost = labPeriods.map((p) =>
      fLab.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.total_timecost || 0), 0)
    );
    const labHours = labPeriods.map((p) =>
      fLab.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.total_hours || 0), 0)
    );
    const labour3 = rolling(labCost, 3);
    const hours3  = rolling(labHours, 3);
    const labourCostChart = {
      data: labPeriods.length > 0
        ? [
            { type: "bar",     name: "Labour Cost (â‚¬)", x: labPeriods, y: labCost,
              marker: { color: "#1565c0" } },
            { type: "scatter", mode: "lines", name: "3m avg",
              x: labPeriods, y: labour3, line: { color: "orange", dash: "dash" } },
          ]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Monthly Labour Cost (CCR)", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "â‚¬", standoff: 8 } },
        legend: { orientation: "h", y: -0.2 },
      },
    };
    const hoursChart = {
      data: labPeriods.length > 0
        ? [
            { type: "bar",     name: "Hours", x: labPeriods, y: labHours,
              marker: { color: "#388e3c" } },
            { type: "scatter", mode: "lines", name: "3m avg",
              x: labPeriods, y: hours3, line: { color: "orange", dash: "dash" } },
          ]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Monthly Booked Hours", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "Stunden", standoff: 8 } },
        legend: { orientation: "h", y: -0.2 },
      },
    };
    const costPerHour = labPeriods.map((p, idx) =>
      labHours[idx] > 0 ? +(labCost[idx] / labHours[idx]).toFixed(2) : 0
    );
    const costPerHourChart = {
      data: labPeriods.length > 0
        ? [{ type: "scatter", mode: "lines+markers", x: labPeriods, y: costPerHour,
             line: { color: "#1976d2" } }]
        : [{ type: "scatter", x: [], y: [] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Labour Cost per Hour", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "â‚¬ / Stunde", standoff: 8 } },
      },
    };

    // 5. Supplier liabilities by month
    const liabPeriods = [...new Set(fLiab.map(periodOf))].sort();
    const liabGross = liabPeriods.map((p) =>
      fLiab.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.total_gross || 0), 0)
    );
    const liabPaid = liabPeriods.map((p) =>
      fLiab.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.paid_sum || 0), 0)
    );
    const liabOut = liabPeriods.map((p) =>
      fLiab.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.outstanding_sum || 0), 0)
    );
    const liabMonthly = {
      data: liabPeriods.length > 0
        ? [
            { type: "bar", name: "Total Gross", x: liabPeriods, y: liabGross,
              marker: { color: "#7b1fa2" }, opacity: 0.7 },
            { type: "bar", name: "Paid",        x: liabPeriods, y: liabPaid,
              marker: { color: "#4caf50" }, opacity: 0.7 },
            { type: "scatter", mode: "lines+markers", name: "Outstanding",
              x: liabPeriods, y: liabOut, line: { color: "#f44336", width: 2 } },
          ]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Supplier Invoices by Month", font: { size: 13 } },
        barmode: "overlay",
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "â‚¬", standoff: 8 } },
        legend: { orientation: "h", y: -0.2 },
      },
    };

    // 6. Top 15 cost centers by total gross (supplier liabilities).
    // Backend cost_center_name join is empty on this dataset (known gap in
    // IMPLEMENTATION_PLAN.md). Fall back to grouping by cost_center_id and
    // label each bar "CC #<id>". Skip rows with NULL cost_center_id so the
    // unassigned bucket doesn't dwarf the top 15.
    const ccMap = {};
    fLiab.forEach((r) => {
      const id = r.cost_center_id;
      if (id == null) return;
      const name = r.cost_center_name && String(r.cost_center_name).trim();
      const k = name ? name : `CC #${id}`;
      if (!ccMap[k]) ccMap[k] = { gross: 0, out: 0 };
      ccMap[k].gross += r.total_gross || 0;
      ccMap[k].out   += r.outstanding_sum || 0;
    });
    const ccSorted = Object.entries(ccMap)
      .sort((a, b) => b[1].gross - a[1].gross)
      .slice(0, 15);
    const ccLabels = ccSorted.map(([k]) => k).reverse();
    const ccGross  = ccSorted.map(([, v]) => v.gross).reverse();
    const ccOut    = ccSorted.map(([, v]) => v.out).reverse();
    const topCC = {
      data: ccLabels.length > 0
        ? [{
            type: "bar", orientation: "h",
            x: ccGross, y: ccLabels,
            marker: {
              color: ccOut,
              colorscale: [[0, "#1a9850"], [0.5, "#ffffbf"], [1, "#d73027"]],
              colorbar: { title: { text: "Ausstehend (â‚¬)" } },
            },
            hovertemplate: "%{y}<br>Gross: %{x:,.0f} â‚¬<extra></extra>",
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Top 15 Cost Centers â€” Supplier Liabilities", font: { size: 13 } },
        margin: { l: 90, r: 30, t: 40, b: 40 },
        xaxis: { title: { text: "Bruttogesamt (â‚¬)" } },
      },
    };

    // 7. Revenue vs Cost comparison
    const allPeriods = [...new Set([
      ...fInv.map(periodOf),
      ...fLiab.map(periodOf),
    ])].sort();
    const revByP  = Object.fromEntries(allPeriods.map((p) => [p,
      fInv.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.total_gross || 0), 0)]));
    const costByP = Object.fromEntries(allPeriods.map((p) => [p,
      fLiab.filter((r) => periodOf(r) === p).reduce((s, r) => s + (r.total_gross || 0), 0)]));
    const revVals  = allPeriods.map((p) => revByP[p]  || 0);
    const costVals = allPeriods.map((p) => costByP[p] || 0);
    const margin   = allPeriods.map((_, i) => revVals[i] - costVals[i]);
    const revVsCost = {
      data: allPeriods.length > 0
        ? [
            { type: "bar", name: "Customer Invoiced", x: allPeriods, y: revVals,
              marker: { color: "#1565c0" }, opacity: 0.8 },
            { type: "bar", name: "Supplier Cost",     x: allPeriods, y: costVals,
              marker: { color: "#f44336" }, opacity: 0.8 },
            { type: "scatter", mode: "lines+markers", name: "Gross Margin",
              x: allPeriods, y: margin, line: { color: "green", width: 2 } },
          ]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Revenue vs Cost (Monthly)", font: { size: 13 } },
        barmode: "group",
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "â‚¬", standoff: 8 } },
        legend: { orientation: "h", y: -0.2 },
      },
    };

    return {
      invAging, statusPie, overdueTrend,
      labourCostChart, hoursChart, costPerHourChart,
      liabMonthly, topCC, revVsCost,
    };
  }, [fInv, fLab, fLiab, invMetric, invChart, pieMetric, showCumulative]);

  const [sortCol, setSortCol] = useState("year");
  const [sortAsc, setSortAsc] = useState(false);
  const RAW_COLS = [
    { id: "year",             label: "Year" },
    { id: "month",            label: "Month" },
    { id: "quarter",          label: "Q" },
    { id: "status",           label: "Status" },
    { id: "invoice_count",    label: "Count" },
    { id: "total_gross",      label: "Gross (â‚¬)",       fmt: fmtEur },
    { id: "total_net",        label: "Net (â‚¬)",         fmt: fmtEur },
    { id: "paid_sum",         label: "Paid (â‚¬)",        fmt: fmtEur },
    { id: "outstanding_sum",  label: "Outstanding (â‚¬)", fmt: fmtEur },
    { id: "avg_days_overdue", label: "Avg Days Overdue" },
  ];
  const sortedInv = useMemo(() => [...fInv].sort((a, b) => {
    const va = a[sortCol] ?? "";
    const vb = b[sortCol] ?? "";
    if (typeof va === "number" && typeof vb === "number") return sortAsc ? va - vb : vb - va;
    return sortAsc
      ? String(va).localeCompare(String(vb))
      : String(vb).localeCompare(String(va));
  }), [fInv, sortCol, sortAsc]);

  if (loading) return (
    <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
      <CircularProgress />
    </Box>
  );

  return (
    <Box sx={{ p: 1 }}>
      {error && <Alert severity="warning" sx={{ mb: 1 }}>{error}</Alert>}

      {/* KPIs â€” value and optional sub on the same line so the card keeps its original height */}
      <Grid container spacing={1} sx={{ mb: 2 }}>
        {kpis.map((k) => (
          <Grid key={k.label} size={{ xs: 6, sm: 4, md: 12 / 5 }}>
            <Card variant="outlined" sx={KPI_CARD_SX}>
              <CardContent sx={KPI_CONTENT_SX}>
                <Typography variant="caption" color="textSecondary" align="center">
                  {k.label}
                </Typography>
                <Box sx={{ display: "flex", alignItems: "baseline", justifyContent: "center", gap: 0.5 }}>
                  <Typography variant="h6" align="center" fontWeight="bold">
                    {k.value}
                  </Typography>
                  {k.sub && (
                    <Typography variant="caption" color="error" sx={{ fontWeight: 600 }}>
                      ({k.sub})
                    </Typography>
                  )}
                </Box>
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>

      {/* Invoice aging â€” wide chart with mode toggles */}
      <Paper variant="outlined" sx={{ p: 1, mb: 1 }}>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mb: 1, alignItems: "center" }}>
          <TextField
            select size="small" label="Metric" value={invMetric}
            onChange={(e) => setInvMetric(e.target.value)}
            sx={{ width: 170 }}
          >
            <MenuItem value="total_gross">Gross Amount (â‚¬)</MenuItem>
            <MenuItem value="invoice_count">Invoice Count</MenuItem>
            <MenuItem value="outstanding_sum">Outstanding (â‚¬)</MenuItem>
          </TextField>
          <ToggleButtonGroup
            size="small" exclusive value={invChart}
            onChange={(_, v) => v && setInvChart(v)}
          >
            <ToggleButton value="stack" sx={{ px: 1, py: 0.25, textTransform: "none", fontSize: "0.7rem" }}>Stacked</ToggleButton>
            <ToggleButton value="group" sx={{ px: 1, py: 0.25, textTransform: "none", fontSize: "0.7rem" }}>Grouped</ToggleButton>
            <ToggleButton value="line"  sx={{ px: 1, py: 0.25, textTransform: "none", fontSize: "0.7rem" }}>Line</ToggleButton>
          </ToggleButtonGroup>
        </Box>
        <Box sx={{ height: 340 }}>
          <Plot data={charts.invAging.data} layout={charts.invAging.layout}
            config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
        </Box>
      </Paper>

      {/* Status pie + overdue trend */}
      <Grid container spacing={1}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
            <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
              <ToggleButtonGroup
                size="small" exclusive value={pieMetric}
                onChange={(_, v) => v && setPieMetric(v)}
              >
                <ToggleButton value="invoice_count" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Count</ToggleButton>
                <ToggleButton value="total_gross"   sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Gross (â‚¬)</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Box sx={{ height: "calc(100% - 36px)" }}>
              <Plot data={charts.statusPie.data} layout={charts.statusPie.layout}
                config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
            </Box>
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
            <Plot data={charts.overdueTrend.data} layout={charts.overdueTrend.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      {/* Labour cost / hours / cost-per-hour */}
      <Grid container spacing={1} sx={{ mt: 0.5 }}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.labourCostChart.data} layout={charts.labourCostChart.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.hoursChart.data} layout={charts.hoursChart.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 260 }}>
            <Plot data={charts.costPerHourChart.data} layout={charts.costPerHourChart.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      {/* Supplier liabilities */}
      <Grid container spacing={1} sx={{ mt: 0.5 }}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
            <Plot data={charts.liabMonthly.data} layout={charts.liabMonthly.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
            <Plot data={charts.topCC.data} layout={charts.topCC.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.revVsCost.data} layout={charts.revVsCost.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      {/* Raw invoice data */}
      <Accordion disableGutters elevation={0} sx={{ mt: 2, "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
          <Typography variant="subtitle2">Raw Invoice Data ({fInv.length} records)</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 1 }}>
          <Box sx={{ display: "flex", gap: 1, mb: 1, alignItems: "center" }}>
            <TextField
              select size="small" label="Sort by" value={sortCol}
              onChange={(e) => setSortCol(e.target.value)}
              sx={{ width: 200 }}
            >
              {RAW_COLS.map((c) => <MenuItem key={c.id} value={c.id}>{c.label}</MenuItem>)}
            </TextField>
            <ToggleButtonGroup
              size="small" exclusive
              value={sortAsc ? "asc" : "desc"}
              onChange={(_, v) => v && setSortAsc(v === "asc")}
            >
              <ToggleButton value="asc"  sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Asc</ToggleButton>
              <ToggleButton value="desc" sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Desc</ToggleButton>
            </ToggleButtonGroup>
          </Box>
          <TableContainer sx={{ maxHeight: 320 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {RAW_COLS.map((c) => (
                    <TableCell key={c.id} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>
                      {c.label}
                    </TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {sortedInv.map((row, idx) => (
                  <TableRow key={idx} hover>
                    {RAW_COLS.map((c) => (
                      <TableCell key={c.id} sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>
                        {c.fmt ? c.fmt(row[c.id]) : (row[c.id] ?? "â€”")}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </AccordionDetails>
      </Accordion>
    </Box>
  );
};

export default BICBFinanceTab;
