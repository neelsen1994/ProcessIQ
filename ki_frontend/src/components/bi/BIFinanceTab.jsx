import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Grid, MenuItem,
  Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import {
  PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX,
} from "./biUtils";

const STATUS_COLORS = {
  OPEN: "#1976d2", DUE_SOON: "#ff9800", OVERDUE: "#f44336",
  BLOCKED: "#9c27b0", PAID: "#4caf50",
};
const BUCKET_LABELS = ["<30d", "30–60d", "60–90d", "90–120d", ">120d"];
const BUCKET_COLORS = ["#4caf50", "#8bc34a", "#ff9800", "#ff5722", "#f44336"];

const BIFinanceTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [invoices, setInvoices]     = useState([]);
  const [salaries, setSalaries]     = useState([]);
  const [liabilities, setLiabilities] = useState([]);
  const [loading, setLoading]       = useState(true);
  const [error, setError]           = useState("");

  useEffect(() => {
    setLoading(true);
    Promise.all([
      biServiceApi.get("/finance/invoices"),
      biServiceApi.get("/finance/salaries?sortAsc=true"),
      biServiceApi.get("/finance/liabilities?sortAsc=true"),
    ])
      .then(([inv, sal, liab]) => {
        const invData  = inv.data  || [];
        const salData  = sal.data  || [];
        const liabData = liab.data || [];
        setInvoices(invData);
        setSalaries(salData);
        setLiabilities(liabData);
        const statuses = [...new Set(invData.map((i) => i.status ? String(i.status) : null).filter(Boolean))];
        const costCenters = [
          ...new Set([
            ...salData.filter((s) => s.cost_center).map((s) => s.cost_center),
            ...liabData.filter((l) => l.cost_center).map((l) => l.cost_center),
          ]),
        ];
        const allYears = [
          ...invData, ...salData, ...liabData,
        ].map((r) => r.year).filter(Boolean);
        onOptionsReady({
          statuses,
          costCenters,
          yearMin: allYears.length ? Math.min(...allYears) : 2010,
          yearMax: allYears.length ? Math.max(...allYears) : new Date().getFullYear(),
        });
      })
      .catch(() => setError("BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, quarters, statuses: fStat, costCenters: fCC, ccSources } = filters;

  const fInv = useMemo(() => {
    const qNums = quarters.map(Number);
    return invoices.filter(
      (i) => {
        const status = String(i.status || "");
        return (
          Number(i.year) >= yearRange[0] &&
          Number(i.year) <= yearRange[1] &&
          qNums.includes(Number(i.quarter)) &&
          (fStat.length === 0 || fStat.includes(status))
        );
      }
    );
  }, [invoices, yearRange, quarters, fStat]);

  const fCostData = useMemo(() => {
    const qNums = quarters.map(Number);
    const sal = salaries.filter(
      (s) =>
        Number(s.year) >= yearRange[0] &&
        Number(s.year) <= yearRange[1] &&
        qNums.includes(Number(s.quarter)) &&
        (fCC.length === 0 || !s.cost_center || fCC.includes(s.cost_center))
    );
    const liab = liabilities.filter(
      (l) =>
        Number(l.year) >= yearRange[0] &&
        Number(l.year) <= yearRange[1] &&
        qNums.includes(Number(l.quarter)) &&
        (fCC.length === 0 || !l.cost_center || fCC.includes(l.cost_center))
    );
    return { sal, liab };
  }, [salaries, liabilities, yearRange, quarters, fCC]);

  const kpis = useMemo(() => {
    const OPEN_STATUSES = ["OPEN", "DUE_SOON", "OVERDUE", "BLOCKED"];
    const openTotal = fInv
      .filter((i) => OPEN_STATUSES.includes(String(i.status || "")))
      .reduce((s, i) => s + (i.total_sum || 0), 0);
    const overdueRows = fInv.filter((i) => String(i.status) === "OVERDUE");
    const overdueCount = overdueRows.reduce((s, i) => s + (i.count || 0), 0);
    const avgDelay = overdueRows.length
      ? overdueRows.reduce((s, i) => s + (i.average_days_overdue || 0), 0) /
        overdueRows.length
      : 0;
    let monthlyTotal = 0;
    if (fInv.length > 0) {
      const maxYear  = Math.max(...fInv.map((i) => i.year));
      const maxMonth = Math.max(...fInv.filter((i) => i.year === maxYear).map((i) => i.month));
      monthlyTotal = fInv
        .filter((i) => i.year === maxYear && i.month === maxMonth)
        .reduce((s, i) => s + (i.total_sum || 0), 0);
    }
    return [
      { label: t("biOpenInvoices"),    value: fmtEur(openTotal) },
      { label: t("biMonthlyRevenue"),  value: fmtEur(monthlyTotal) },
      { label: t("biOverdueBills"),    value: String(overdueCount) },
      {
        label: t("biAvgPaymentDelay"),
        value: avgDelay > 0 ? `${Math.round(avgDelay)} ${t("daysUnit")}` : "—",
      },
    ];
  }, [fInv, t]);

  const charts = useMemo(() => {
    const { sal, liab } = fCostData;
    const activeSources = ccSources || ["Salaries", "Liabilities"];

    // 1. Invoice status donut — labels in legend, percent inside slices
    const statusMap = fInv.reduce((acc, i) => {
      const s = String(i.status || "");
      acc[s] = (acc[s] || 0) + (i.total_sum || 0);
      return acc;
    }, {});
    const statusPie = {
      data: [{
        type: "pie",
        labels: Object.keys(statusMap),
        values: Object.values(statusMap),
        hole: 0.3,
        marker: { colors: Object.keys(statusMap).map((s) => STATUS_COLORS[s] || "#888") },
        textinfo: "percent",
        textposition: "inside",
        automargin: true,
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("finInvoiceStatus"), font: { size: 13 } },
        showlegend: true,
        legend: { orientation: "h", y: -0.15, x: 0.5, xanchor: "center" },
        margin: { l: 20, r: 20, t: 40, b: 60 },
      },
    };

    // 2. Overdue by age bucket
    const buckets = [0, 0, 0, 0, 0];
    fInv.filter((i) => String(i.status) === "OVERDUE").forEach((i) => {
      const d = i.average_days_overdue || 0;
      const idx = d < 30 ? 0 : d < 60 ? 1 : d < 90 ? 2 : d < 120 ? 3 : 4;
      buckets[idx] += i.count || 0;
    });
    const overdueBuckets = {
      data: [{
        type: "bar",
        x: BUCKET_LABELS,
        y: buckets,
        marker: { color: BUCKET_COLORS },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("finOverdueByAge"), font: { size: 13 } },
        xaxis: { title: { text: "Überfälligkeit (Tage)" } },
        yaxis: { title: { text: "Anzahl Rechnungen", standoff: 8 } },
      },
    };

    // 3. Cost center treemap — respects ccSources filter
    const ccMap = {};
    [
      ...(activeSources.includes("Salaries")     ? sal.map((s) => ({ cc: s.cost_center, v: s.total_sum || 0 })) : []),
      ...(activeSources.includes("Liabilities")  ? liab.map((l) => ({ cc: l.cost_center, v: l.total_sum || 0 })) : []),
    ].filter((r) => r.cc).forEach((r) => {
      ccMap[r.cc] = (ccMap[r.cc] || 0) + r.v;
    });
    const ccKeys = Object.keys(ccMap).filter((k) => ccMap[k] > 0);
    const ccTreemap = {
      data: ccKeys.length > 0
        ? [{
            type: "treemap",
            labels: ccKeys,
            parents: ccKeys.map(() => ""),
            values: ccKeys.map((k) => ccMap[k]),
            textinfo: "label+value+percent root",
          }]
        : [{ type: "bar", x: ["—"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("finCostCenter"), font: { size: 13 } },
        margin: { t: 40, l: 0, r: 0, b: 0 },
      },
    };

    // 4. Quarterly heatmap — respects ccSources filter and yearRange
    const allCcRows = [
      ...(activeSources.includes("Salaries")
        ? sal.filter((s) => s.cost_center).map((s) => ({
            cc: s.cost_center,
            period: `${s.year}-Q${s.quarter}`,
            v: s.total_sum || 0,
          }))
        : []),
      ...(activeSources.includes("Liabilities")
        ? liab.filter((l) => l.cost_center).map((l) => ({
            cc: l.cost_center,
            period: `${l.year}-Q${l.quarter}`,
            v: l.total_sum || 0,
          }))
        : []),
    ];
    const hmCCs      = [...new Set(allCcRows.map((r) => r.cc))];
    const hmPeriods  = [...new Set(allCcRows.map((r) => r.period))].sort();
    const hmZ = hmCCs.map((cc) =>
      hmPeriods.map((p) =>
        allCcRows.filter((r) => r.cc === cc && r.period === p).reduce((s, r) => s + r.v, 0)
      )
    );
    const heatmap = {
      data: hmCCs.length > 0
        ? [{ type: "heatmap", x: hmPeriods, y: hmCCs, z: hmZ, colorscale: "Turbo" }]
        : [{ type: "bar", x: ["—"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("finQuarterlyHeatmap"), font: { size: 13 } },
        xaxis: { title: { text: "Quartal", standoff: 12 }, tickangle: -45 , automargin: true },
        yaxis: { title: { text: "Kostenstelle", standoff: 8 } },
      },
    };

    // 5. Monthly cost trend (liabilities)
    const trendMap = liab.reduce((acc, l) => {
      const period = `${l.year}-${String(l.month).padStart(2, "0")}`;
      acc[period] = (acc[period] || 0) + (l.total_sum || 0);
      return acc;
    }, {});
    const sortedP = Object.keys(trendMap).sort();
    const trendLine = {
      data: [{
        type: "scatter",
        mode: "lines+markers",
        x: sortedP,
        y: sortedP.map((p) => trendMap[p]),
        line: { color: "#1976d2" },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("finMonthlyTrend"), font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45 , automargin: true },
        yaxis: { title: { text: "€", standoff: 8 } },
      },
    };

    return { statusPie, overdueBuckets, ccTreemap, heatmap, trendLine };
  }, [fInv, fCostData, ccSources, fStat, t]);

  const [sortCol, setSortCol] = useState("year");
  const [sortAsc, setSortAsc] = useState(false);

  const TABLE_COLS = [
    { id: "year",                 label: "Year" },
    { id: "month",                label: "Month" },
    { id: "quarter",              label: "Q" },
    { id: "status",               label: "Status" },
    { id: "count",                label: "Count" },
    { id: "total_sum",            label: "Total (€)",        fmt: (v) => fmtEur(v) },
    { id: "paid_sum",             label: "Paid (€)",         fmt: (v) => fmtEur(v) },
    { id: "average_days_overdue", label: "Avg Days Overdue" },
    { id: "dunning_level",        label: "Dunning Lvl" },
  ];

  const sortedInv = useMemo(() => {
    return [...fInv].sort((a, b) => {
      const va = a[sortCol] ?? "";
      const vb = b[sortCol] ?? "";
      if (typeof va === "number" && typeof vb === "number") return sortAsc ? va - vb : vb - va;
      return sortAsc
        ? String(va).localeCompare(String(vb))
        : String(vb).localeCompare(String(va));
    });
  }, [fInv, sortCol, sortAsc]);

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
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.statusPie.data} layout={charts.statusPie.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.overdueBuckets.data} layout={charts.overdueBuckets.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.ccTreemap.data} layout={charts.ccTreemap.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.heatmap.data} layout={charts.heatmap.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot data={charts.trendLine.data} layout={charts.trendLine.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      {/* Raw invoice data table */}
      <Accordion disableGutters elevation={0} sx={{ mt: 2, "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
          <Typography variant="subtitle2">
            Raw Invoice Data ({fInv.length} records)
          </Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 1 }}>
          <Box sx={{ display: "flex", gap: 1, mb: 1, alignItems: "center" }}>
            <TextField
              select size="small" label="Sort by" value={sortCol}
              onChange={(e) => setSortCol(e.target.value)}
              sx={{ width: 180 }}
            >
              {TABLE_COLS.map((c) => <MenuItem key={c.id} value={c.id}>{c.label}</MenuItem>)}
            </TextField>
            <ToggleButtonGroup
              size="small" exclusive
              value={sortAsc ? "asc" : "desc"}
              onChange={(_, v) => v && setSortAsc(v === "asc")}
            >
              <ToggleButton value="asc" sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Asc</ToggleButton>
              <ToggleButton value="desc" sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Desc</ToggleButton>
            </ToggleButtonGroup>
          </Box>
          <TableContainer sx={{ maxHeight: 320 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {TABLE_COLS.map((c) => (
                    <TableCell key={c.id} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>
                      {c.label}
                    </TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {sortedInv.map((row, idx) => (
                  <TableRow key={idx} hover>
                    {TABLE_COLS.map((c) => (
                      <TableCell key={c.id} sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>
                        {c.fmt ? c.fmt(row[c.id]) : (row[c.id] ?? "—")}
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

export default BIFinanceTab;
