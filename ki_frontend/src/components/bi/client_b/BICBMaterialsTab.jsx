import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, Checkbox, CircularProgress, Divider, FormControlLabel, Grid, MenuItem,
  Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../../plot";
import { biClientBApi } from "../../../api";
import {
  PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX,
} from "../biUtils";

const PALETTE = [
  "#1976d2", "#ff9800", "#4caf50", "#f44336", "#9c27b0",
  "#00bcd4", "#ff5722", "#8bc34a", "#3f51b5", "#e91e63",
  "#009688", "#ffc107", "#795548", "#607d8b", "#673ab7",
];
const colorFor = (idx) => PALETTE[idx % PALETTE.length];

const CACHE = {
  monthly: "gott:materials/monthly/v1",
  top:     "gott:materials/top/v1",
  byType:  "gott:materials/by-type/v1",
  stock:   "gott:materials/stock/v1",
};
const cacheGet = (k) => { try { return JSON.parse(sessionStorage.getItem(k) || "null"); } catch { return null; } };
const cacheSet = (k, v) => { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch {} };

const BICBMaterialsTab = ({ filters, onOptionsReady }) => {
  const [monthly, setMonthly] = useState([]);
  const [top,     setTop]     = useState([]);
  const [byType,  setByType]  = useState([]);
  const [stock,   setStock]   = useState([]);
  const [load,    setLoad]    = useState({ monthly: true, top: true, byType: true, stock: true });
  const [error,   setError]   = useState("");

  // Chart-mode toggles (matching Streamlit knobs)
  const [monMetric, setMonMetric] = useState("total_cost");  // total_cost | usage_events | total_quantity
  const [monChart,  setMonChart]  = useState("area");        // area | bar | line
  const [pieMetric, setPieMetric] = useState("total_cost");  // total_cost | usage_events | material_count
  const [topMetric, setTopMetric] = useState("total_cost");  // total_cost | usage_count | total_quantity

  // Stock UI
  const [stockSearch, setStockSearch] = useState("");
  const [stockSort,   setStockSort]   = useState("stock_quantity");
  const [showZero,    setShowZero]    = useState(false);

  useEffect(() => {
    const cM = cacheGet(CACHE.monthly);
    const cT = cacheGet(CACHE.top);
    const cB = cacheGet(CACHE.byType);
    const cS = cacheGet(CACHE.stock);
    if (cM) { setMonthly(cM); setLoad((s) => ({ ...s, monthly: false })); }
    if (cT) { setTop(cT);     setLoad((s) => ({ ...s, top:     false })); }
    if (cB) { setByType(cB);  setLoad((s) => ({ ...s, byType:  false })); }
    if (cS) { setStock(cS);   setLoad((s) => ({ ...s, stock:   false })); }

    const pushOpts = (m, t, b) => {
      const yrs = (m || []).map((x) => x.year).filter((y) => y != null);
      const types = [
        ...((m || []).map((x) => x.material_type)),
        ...((b || []).map((x) => x.material_type)),
        ...((t || []).map((x) => x.material_type)),
      ].filter(Boolean);
      const opts = {};
      const distinctTypes = [...new Set(types)].sort();
      if (distinctTypes.length) opts.materialTypes = distinctTypes;
      if (yrs.length) {
        opts.yearMin = Math.min(...yrs);
        opts.yearMax = Math.max(...yrs);
      }
      if (Object.keys(opts).length) onOptionsReady(opts);
    };

    pushOpts(cM, cT, cB);

    if (!cM) {
      biClientBApi.get("/materials/monthly")
        .then((r) => { const d = r.data || []; setMonthly(d); cacheSet(CACHE.monthly, d); pushOpts(d, cT, cB); })
        .catch(() => setError((p) => p || "Materials monthly fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, monthly: false })));
    }
    if (!cT) {
      biClientBApi.get("/materials/top")
        .then((r) => { const d = r.data || []; setTop(d); cacheSet(CACHE.top, d); pushOpts(cM, d, cB); })
        .catch(() => setError((p) => p || "Top materials fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, top: false })));
    }
    if (!cB) {
      biClientBApi.get("/materials/by-type")
        .then((r) => { const d = r.data || []; setByType(d); cacheSet(CACHE.byType, d); pushOpts(cM, cT, d); })
        .catch(() => setError((p) => p || "Materials by-type fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, byType: false })));
    }
    if (!cS) {
      biClientBApi.get("/materials/stock")
        .then((r) => { const d = r.data || []; setStock(d); cacheSet(CACHE.stock, d); })
        .catch(() => setError((p) => p || "Stock fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, stock: false })));
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, materialTypes: fTypes, topN } = filters;

  const fMon = useMemo(() => monthly.filter((m) =>
    m.year != null && m.year >= yearRange[0] && m.year <= yearRange[1] &&
    (fTypes.length === 0 || fTypes.includes(m.material_type))
  ), [monthly, yearRange, fTypes]);

  const fTop = useMemo(() =>
    fTypes.length === 0 ? top : top.filter((t) => fTypes.includes(t.material_type))
  , [top, fTypes]);

  const fByType = useMemo(() =>
    fTypes.length === 0 ? byType : byType.filter((t) => fTypes.includes(t.material_type))
  , [byType, fTypes]);

  const fStock = useMemo(() =>
    fTypes.length === 0 ? stock : stock.filter((s) => fTypes.includes(s.material_type))
  , [stock, fTypes]);

  // â”€â”€ KPIs â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const kpis = useMemo(() => {
    const totalSpend = fMon.reduce((s, r) => s + (r.total_cost || 0), 0);
    const events = fMon.reduce((s, r) => s + (r.usage_events || 0), 0);
    const nTypes = new Set((byType || []).map((r) => r.material_type)).size;
    const inStockLines = fStock.filter((r) => (r.stock_quantity || 0) > 0).length;
    return [
      { label: "Total Material Spend",  value: load.monthly && fMon.length === 0 ? "â€¦" : fmtEur(totalSpend) },
      { label: "Usage Events",          value: load.monthly && fMon.length === 0 ? "â€¦" : Math.round(events).toLocaleString() },
      { label: "Material Types",        value: load.byType  && byType.length === 0 ? "â€¦" : String(nTypes) },
      { label: "In-stock Item Lines",   value: load.stock   && stock.length === 0 ? "â€¦" : inStockLines.toLocaleString() },
    ];
  }, [fMon, byType, fStock, stock, load]);

  // â”€â”€ Charts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const charts = useMemo(() => {
    const periodOf = (r) => `${r.year}-${String(r.month).padStart(2, "0")}`;

    // 1. Monthly spend by material type
    const periods = [...new Set(fMon.map(periodOf))].sort();
    const types = [...new Set(fMon.map((m) => m.material_type))].sort();
    const seriesData = types.map((ty, i) => {
      const y = periods.map((p) =>
        fMon.filter((r) => periodOf(r) === p && r.material_type === ty)
            .reduce((s, r) => s + (r[monMetric] || 0), 0)
      );
      const base = { name: ty, x: periods, y, marker: { color: colorFor(i) } };
      if (monChart === "line")
        return { ...base, type: "scatter", mode: "lines+markers", line: { color: colorFor(i) } };
      if (monChart === "area")
        return { ...base, type: "scatter", mode: "lines", stackgroup: "one", line: { color: colorFor(i) } };
      return { ...base, type: "bar" };
    });
    const monthlyChart = {
      data: seriesData.length > 0 ? seriesData : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: {
          text: monMetric === "total_cost" ? "Material Spend by Month (Stacked by Type)"
              : monMetric === "usage_events" ? "Usage Events by Month"
              : "Quantity by Month",
          font: { size: 13 },
        },
        barmode: monChart === "bar" ? "stack" : undefined,
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: monMetric === "total_cost" ? "â‚¬" : "Anzahl/Menge", standoff: 8 } },
        legend: { orientation: "h", y: -0.25 },
      },
    };

    // 2. Material type breakdown pie
    const pieMap = fByType.reduce((acc, r) => {
      const k = r.material_type || "â€”";
      if (!acc[k]) acc[k] = { total_cost: 0, usage_events: 0, material_count: 0 };
      acc[k].total_cost     += r.total_cost     || 0;
      acc[k].usage_events   += r.usage_events   || 0;
      acc[k].material_count += r.material_count || 0;
      return acc;
    }, {});
    // Plotly's pie can't render negative values â€” filter them out (some types have negative cost from credit notes).
    const pieKeys = Object.keys(pieMap).filter((k) => (pieMap[k][pieMetric] || 0) > 0);
    const typePie = {
      data: pieKeys.length > 0
        ? [{
            type: "pie",
            labels: pieKeys,
            values: pieKeys.map((k) => pieMap[k][pieMetric]),
            hole: 0.4,
            marker: { colors: pieKeys.map((_, i) => colorFor(i)) },
            textinfo: "percent",
            textposition: "inside",
            insidetextorientation: "horizontal",
            automargin: true,
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: `Material Types â€” ${pieMetric === "total_cost" ? "Total Cost" : pieMetric === "usage_events" ? "Usage Events" : "Material Count"}`, font: { size: 13 } },
        showlegend: true,
        legend: { orientation: "h", y: -0.15, x: 0.5, xanchor: "center" },
        margin: { l: 20, r: 20, t: 40, b: 60 },
      },
    };

    // 3. Top N materials by selected metric
    const sortedTop = [...fTop].sort((a, b) => (b[topMetric] || 0) - (a[topMetric] || 0)).slice(0, topN || 20);
    const top20Series = {};
    sortedTop.forEach((m, i) => {
      const k = m.material_type || "Unbekannt";
      if (!top20Series[k]) top20Series[k] = { x: [], y: [], color: colorFor(Object.keys(top20Series).length) };
      top20Series[k].x.unshift(m[topMetric] || 0);
      top20Series[k].y.unshift(m.material_name || `#${m.mat_id}`);
    });
    const topTraces = Object.entries(top20Series).map(([type, s]) => ({
      type: "bar", orientation: "h", name: type,
      x: s.x, y: s.y, marker: { color: s.color },
    }));
    const topChart = {
      data: topTraces.length > 0 ? topTraces : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: `Top ${topN || 20} Materials by ${topMetric === "total_cost" ? "Total Cost" : topMetric === "usage_count" ? "Usage Count" : "Quantity"}`, font: { size: 13 } },
        barmode: "stack",
        margin: { l: 230, r: 30, t: 40, b: 40 },
        xaxis: { title: { text: topMetric === "total_cost" ? "â‚¬" : "Anzahl/Menge", standoff: 8 }, automargin: true },
        legend: { orientation: "h", y: -0.2 },
      },
    };

    return { monthlyChart, typePie, topChart };
  }, [fMon, fByType, fTop, monMetric, monChart, pieMetric, topMetric, topN]);

  // â”€â”€ Stock filtering for table + top-20 bar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const sStock = useMemo(() => {
    let arr = [...fStock];
    if (stockSearch.trim()) {
      const q = stockSearch.toLowerCase();
      arr = arr.filter((r) => (r.material_name || "").toLowerCase().includes(q));
    }
    if (!showZero) arr = arr.filter((r) => (r.stock_quantity || 0) > 0);
    arr.sort((a, b) => {
      const va = a[stockSort] ?? "";
      const vb = b[stockSort] ?? "";
      if (typeof va === "number" && typeof vb === "number") return vb - va; // numeric desc
      return String(va).localeCompare(String(vb));
    });
    return arr;
  }, [fStock, stockSearch, showZero, stockSort]);

  const stockTop20 = useMemo(() => {
    const top20 = [...sStock]
      .filter((r) => (r.stock_quantity || 0) > 0)
      .sort((a, b) => (b.stock_quantity || 0) - (a.stock_quantity || 0))
      .slice(0, 20)
      .reverse();
    const byType = {};
    top20.forEach((r) => {
      const k = r.material_type || "Unbekannt";
      if (!byType[k]) byType[k] = { x: [], y: [], color: colorFor(Object.keys(byType).length) };
      byType[k].x.push(r.stock_quantity || 0);
      byType[k].y.push(r.material_name || `#${r.mat_id}`);
    });
    const traces = Object.entries(byType).map(([type, s]) => ({
      type: "bar", orientation: "h", name: type,
      x: s.x, y: s.y, marker: { color: s.color },
    }));
    return {
      data: traces.length > 0 ? traces : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Top 20 In-stock Items", font: { size: 13 } },
        barmode: "stack",
        margin: { l: 220, r: 30, t: 40, b: 40 },
        xaxis: { title: { text: "Menge" } },
        legend: { orientation: "h", y: -0.2 },
      },
    };
  }, [sStock]);

  const allEmpty = monthly.length === 0 && top.length === 0 && byType.length === 0 && stock.length === 0;
  const allLoading = load.monthly && load.top && load.byType && load.stock;
  if (allEmpty && allLoading) return (
    <Box sx={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", p: 4, gap: 1 }}>
      <CircularProgress />
      <Typography variant="caption" color="textSecondary">Fetching materials dataâ€¦</Typography>
    </Box>
  );

  const InlineLoader = ({ label }) => (
    <Box sx={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", p: 4, gap: 1 }}>
      <CircularProgress size={24} />
      <Typography variant="caption" color="textSecondary">{label}</Typography>
    </Box>
  );

  return (
    <Box sx={{ p: 1 }}>
      {error && <Alert severity="warning" sx={{ mb: 1 }}>{error}</Alert>}

      {/* KPIs */}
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

      {/* â”€â”€â”€ Monthly material spend â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mt: 1, mb: 1, fontWeight: 600 }}>ðŸ“ˆ Monthly Material Spend by Type</Typography>
      {load.monthly && monthly.length === 0
        ? <InlineLoader label="Loading monthly material usageâ€¦" />
        : (
          <Paper variant="outlined" sx={{ p: 1, mb: 1 }}>
            <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mb: 1, alignItems: "center" }}>
              <TextField
                select size="small" label="Metric" value={monMetric}
                onChange={(e) => setMonMetric(e.target.value)}
                sx={{ width: 170 }}
              >
                <MenuItem value="total_cost">Total Cost (â‚¬)</MenuItem>
                <MenuItem value="usage_events">Usage Events</MenuItem>
                <MenuItem value="total_quantity">Quantity</MenuItem>
              </TextField>
              <ToggleButtonGroup
                size="small" exclusive value={monChart}
                onChange={(_, v) => v && setMonChart(v)}
              >
                <ToggleButton value="area" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Stacked area</ToggleButton>
                <ToggleButton value="bar"  sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Stacked bar</ToggleButton>
                <ToggleButton value="line" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Lines</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Box sx={{ height: 340 }}>
              <Plot data={charts.monthlyChart.data} layout={charts.monthlyChart.layout}
                config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
            </Box>
          </Paper>
        )}

      <Divider sx={{ my: 3 }} />

      {/* â”€â”€â”€ Type breakdown â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mb: 1, fontWeight: 600 }}>ðŸ§© Material Type Breakdown</Typography>
      {load.byType && byType.length === 0
        ? <InlineLoader label="Loading material typesâ€¦" />
        : (
          <Grid container spacing={1}>
            <Grid size={{ xs: 12, md: 6 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360 }}>
                <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
                  <ToggleButtonGroup
                    size="small" exclusive value={pieMetric}
                    onChange={(_, v) => v && setPieMetric(v)}
                  >
                    <ToggleButton value="total_cost"     sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Cost</ToggleButton>
                    <ToggleButton value="usage_events"   sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Events</ToggleButton>
                    <ToggleButton value="material_count" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Materials</ToggleButton>
                  </ToggleButtonGroup>
                </Box>
                <Box sx={{ height: "calc(100% - 36px)" }}>
                  <Plot data={charts.typePie.data} layout={charts.typePie.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Box>
              </Paper>
            </Grid>
            <Grid size={{ xs: 12, md: 6 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360, overflow: "auto" }}>
                <Typography variant="caption" color="textSecondary" sx={{ display: "block", mb: 0.5 }}>
                  Material Type Summary
                </Typography>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      {["Type", "Materials", "Usage Events", "Total Cost"].map((h) => (
                        <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>{h}</TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {[...fByType].sort((a, b) => (b.total_cost || 0) - (a.total_cost || 0)).map((r, idx) => (
                      <TableRow key={idx} hover>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{r.material_type || "â€”"}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{r.material_count ?? 0}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{r.usage_events ?? 0}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap", color: (r.total_cost || 0) < 0 ? "error.main" : "inherit" }}>{fmtEur(r.total_cost)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Paper>
            </Grid>
          </Grid>
        )}

      <Divider sx={{ my: 3 }} />

      {/* â”€â”€â”€ Top N materials â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mb: 1, fontWeight: 600 }}>ðŸ† Top Materials</Typography>
      {load.top && top.length === 0
        ? <InlineLoader label="Loading top materialsâ€¦" />
        : (
          <Paper variant="outlined" sx={{ p: 1, mb: 1 }}>
            <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
              <ToggleButtonGroup
                size="small" exclusive value={topMetric}
                onChange={(_, v) => v && setTopMetric(v)}
              >
                <ToggleButton value="total_cost"     sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Total Cost (â‚¬)</ToggleButton>
                <ToggleButton value="usage_count"    sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Usage Count</ToggleButton>
                <ToggleButton value="total_quantity" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Quantity</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Box sx={{ height: Math.max(400, (topN || 20) * 24) }}>
              <Plot data={charts.topChart.data} layout={charts.topChart.layout}
                config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
            </Box>
          </Paper>
        )}

      <Divider sx={{ my: 3 }} />

      {/* â”€â”€â”€ Stock overview â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mb: 1, fontWeight: 600 }}>ðŸ“¦ Stock Overview</Typography>
      {load.stock && stock.length === 0
        ? <InlineLoader label="Loading stockâ€¦" />
        : (
          <>
            <Paper variant="outlined" sx={{ p: 1, mb: 1 }}>
              <Box sx={{ height: 520 }}>
                <Plot data={stockTop20.data} layout={stockTop20.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Box>
            </Paper>

            <Accordion disableGutters elevation={0} sx={{ "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
              <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
                <Typography variant="subtitle2">Stock Table ({sStock.length} items)</Typography>
              </AccordionSummary>
              <AccordionDetails sx={{ p: 1 }}>
                <Box sx={{ display: "flex", gap: 1, mb: 1, alignItems: "center", flexWrap: "wrap" }}>
                  <TextField
                    size="small" placeholder="Search materialâ€¦" value={stockSearch}
                    onChange={(e) => setStockSearch(e.target.value)}
                    sx={{ width: 200 }}
                  />
                  <TextField
                    select size="small" label="Sort by" value={stockSort}
                    onChange={(e) => setStockSort(e.target.value)}
                    sx={{ width: 180 }}
                  >
                    <MenuItem value="stock_quantity">Quantity</MenuItem>
                    <MenuItem value="material_name">Material name</MenuItem>
                    <MenuItem value="material_type">Material type</MenuItem>
                  </TextField>
                  <FormControlLabel
                    control={<Checkbox size="small" checked={showZero} onChange={(e) => setShowZero(e.target.checked)} />}
                    label={<Typography variant="caption">Include zero-quantity rows</Typography>}
                  />
                </Box>
                <TableContainer sx={{ maxHeight: 360 }}>
                  <Table size="small" stickyHeader>
                    <TableHead>
                      <TableRow>
                        {["Material", "Type", "Quantity", "Locations"].map((h) => (
                          <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>{h}</TableCell>
                        ))}
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {sStock.slice(0, 500).map((r, idx) => (
                        <TableRow key={idx} hover>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{r.material_name || "â€”"}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{r.material_type || "â€”"}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{(r.stock_quantity || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{r.location_count ?? 0}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
                {sStock.length > 500 && (
                  <Typography variant="caption" color="textSecondary" sx={{ mt: 0.5, display: "block" }}>
                    Showing first 500 of {sStock.length} stock items.
                  </Typography>
                )}
              </AccordionDetails>
            </Accordion>
          </>
        )}
    </Box>
  );
};

export default BICBMaterialsTab;
