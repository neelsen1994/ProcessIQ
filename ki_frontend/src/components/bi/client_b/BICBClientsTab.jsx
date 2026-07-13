import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Divider, Grid, MenuItem,
  Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../../plot";
import { biClientBApi } from "../../../api";
import {
  PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX,
} from "../biUtils";

// Distinct, readable colors for status categories. Fallback to Plotly's defaults
// for anything beyond the palette length.
const PALETTE = [
  "#1976d2", "#ff9800", "#4caf50", "#f44336", "#9c27b0",
  "#00bcd4", "#ff5722", "#8bc34a", "#3f51b5", "#e91e63",
  "#009688", "#ffc107", "#795548", "#607d8b", "#673ab7",
];
const colorFor = (idx) => PALETTE[idx % PALETTE.length];

const yearOf = (iso) => {
  if (!iso) return null;
  const y = parseInt(String(iso).slice(0, 4), 10);
  return Number.isFinite(y) ? y : null;
};

const monthOf = (iso) => (iso ? String(iso).slice(0, 7) : null); // YYYY-MM

// sessionStorage cache so the second open within a browser session is instant.
// Bump the suffix to invalidate if response shape changes.
const CACHE = {
  clients:  "gott:clients/v1",
  orders:   "gott:orders/v1",
  projects: "gott:projects/v1",
};
const cacheGet = (key) => {
  try { return JSON.parse(sessionStorage.getItem(key) || "null"); } catch { return null; }
};
const cacheSet = (key, value) => {
  try { sessionStorage.setItem(key, JSON.stringify(value)); } catch {}
};

const BICBClientsTab = ({ filters, onOptionsReady }) => {
  const [clients, setClients] = useState([]);
  const [orders,  setOrders]  = useState([]);
  const [projects, setProjects] = useState([]);
  const [load, setLoad] = useState({ clients: true, orders: true, projects: true });
  const [error,   setError]   = useState("");

  // Per-chart UI knobs
  const [cliMetric,  setCliMetric]  = useState("total_invoiced_gross");
  const [ordMetric,  setOrdMetric]  = useState("count");          // count | invoiced_gross
  const [ordPie,     setOrdPie]     = useState("count");          // count | invoiced_gross
  const [geoMetric,  setGeoMetric]  = useState("total_invoiced_gross"); // total_invoiced_gross | clients

  // Progressive load:
  //   1. Hydrate from sessionStorage immediately (instant on repeat opens).
  //   2. Fetch each endpoint independently â€” orders/projects (fast) populate
  //      their sub-tabs within seconds, while /clients/ (~2Â½ min) loads
  //      in the background and only blocks the Customers sub-tab.
  //   3. Push filter options whenever new data arrives; the parent merges
  //      partial option updates.
  useEffect(() => {
    const cachedCli = cacheGet(CACHE.clients);
    const cachedOrd = cacheGet(CACHE.orders);
    const cachedPrj = cacheGet(CACHE.projects);

    if (cachedCli) { setClients(cachedCli);  setLoad((s) => ({ ...s, clients:  false })); }
    if (cachedOrd) { setOrders(cachedOrd);   setLoad((s) => ({ ...s, orders:   false })); }
    if (cachedPrj) { setProjects(cachedPrj); setLoad((s) => ({ ...s, projects: false })); }

    // Compute and emit options based on whichever buckets are populated.
    const pushOpts = (cli, ord, prj) => {
      const allYears = [
        ...(ord || []).map((o) => yearOf(o.created_date)),
        ...(prj || []).map((p) => yearOf(p.created_date)),
      ].filter((y) => y != null);
      const opts = {};
      if (cli) opts.countries        = [...new Set(cli.map((c) => c.country_name).filter(Boolean))].sort();
      if (ord) opts.orderStatuses    = [...new Set(ord.map((o) => o.order_status).filter(Boolean))].sort();
      if (prj) opts.projectStatuses  = [...new Set(prj.map((p) => p.project_status).filter(Boolean))].sort();
      if (allYears.length) {
        opts.yearMin = Math.min(...allYears);
        opts.yearMax = Math.max(...allYears);
      }
      if (Object.keys(opts).length) onOptionsReady(opts);
    };

    pushOpts(cachedCli, cachedOrd, cachedPrj);

    if (!cachedOrd) {
      biClientBApi.get("/orders/")
        .then((r) => {
          const data = r.data || [];
          setOrders(data);
          cacheSet(CACHE.orders, data);
          pushOpts(null, data, cachedPrj);
        })
        .catch(() => setError((p) => p || "Orders fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, orders: false })));
    }

    if (!cachedPrj) {
      biClientBApi.get("/projects/")
        .then((r) => {
          const data = r.data || [];
          setProjects(data);
          cacheSet(CACHE.projects, data);
          pushOpts(null, cachedOrd, data);
        })
        .catch(() => setError((p) => p || "Projects fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, projects: false })));
    }

    if (!cachedCli) {
      biClientBApi.get("/clients/")
        .then((r) => {
          const data = r.data || [];
          setClients(data);
          cacheSet(CACHE.clients, data);
          pushOpts(data, null, null);
        })
        .catch(() => setError((p) => p || "Clients fetch failed (slow endpoint)."))
        .finally(() => setLoad((s) => ({ ...s, clients: false })));
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, countries: fCountries, orderStatuses: fOStat, projectStatuses: fPStat, topN } = filters;

  const fCli = useMemo(() => {
    if (!fCountries || fCountries.length === 0) return clients;
    return clients.filter((c) => fCountries.includes(c.country_name));
  }, [clients, fCountries]);

  const fOrd = useMemo(() => orders.filter((o) => {
    const y = yearOf(o.created_date);
    if (y == null) return false;
    if (y < yearRange[0] || y > yearRange[1]) return false;
    if (fOStat.length > 0 && !fOStat.includes(o.order_status)) return false;
    return true;
  }), [orders, yearRange, fOStat]);

  const fPrj = useMemo(() => projects.filter((p) => {
    const y = yearOf(p.created_date);
    if (y == null) return false;
    if (y < yearRange[0] || y > yearRange[1]) return false;
    if (fPStat.length > 0 && !fPStat.includes(p.project_status)) return false;
    return true;
  }), [projects, yearRange, fPStat]);

  // KPIs â€” show "â€¦" for clients-dependent metrics while /clients/ is still in flight.
  const kpis = useMemo(() => {
    const cliReady = !load.clients;
    const totalInvoiced = fCli.reduce((s, c) => s + (c.total_invoiced_gross || 0), 0);
    const activeClients = fCli.filter((c) => (c.order_count || 0) > 0).length;
    const avgInv = activeClients > 0 ? totalInvoiced / activeClients : 0;
    return [
      { label: "Active Clients (with orders)", value: cliReady ? activeClients.toLocaleString() : "â€¦" },
      { label: "Total Invoiced Gross",         value: cliReady ? fmtEur(totalInvoiced)          : "â€¦" },
      { label: "Avg Invoiced / Active Client", value: cliReady ? fmtEur(avgInv)                 : "â€¦" },
      { label: "Orders (filtered)",            value: load.orders   ? "â€¦" : fOrd.length.toLocaleString() },
      { label: "Projects (filtered)",          value: load.projects ? "â€¦" : fPrj.length.toLocaleString() },
    ];
  }, [fCli, fOrd, fPrj, load]);

  // â”€â”€ Customers sub-tab charts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const customersCharts = useMemo(() => {
    const metricLabel = {
      total_invoiced_gross: "Bruttobetrag (â‚¬)",
      total_invoiced_net:   "Nettobetrag (â‚¬)",
      total_cost:           "Gesamtkosten (â‚¬)",
    }[cliMetric];

    const sorted = [...fCli].sort((a, b) => (b[cliMetric] || 0) - (a[cliMetric] || 0)).slice(0, topN || 20);
    const top = [...sorted].reverse(); // horizontal bar reads bottom -> top
    const topCustomers = {
      data: top.length > 0
        ? [{
            type: "bar", orientation: "h",
            x: top.map((c) => c[cliMetric] || 0),
            y: top.map((c) => c.customer_name || `#${c.cus_id}`),
            marker: { color: top.map((c) => c[cliMetric] || 0), colorscale: "Blues" },
            hovertemplate: "%{y}<br>" + metricLabel + ": %{x:,.0f}<extra></extra>",
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: `Top ${topN || 20} Customers by ${metricLabel}`, font: { size: 13 } },
        margin: { l: 220, r: 30, t: 40, b: 40 },
        xaxis: { title: { text: metricLabel, standoff: 8 }, automargin: true },
      },
    };

    // Choropleth: clients/countries
    const geoMap = {};
    fCli.filter((c) => c.country_iso3).forEach((c) => {
      const k = c.country_iso3;
      if (!geoMap[k]) geoMap[k] = { iso3: k, name: c.country_name, clients: 0, total_invoiced_gross: 0 };
      geoMap[k].clients += 1;
      geoMap[k].total_invoiced_gross += c.total_invoiced_gross || 0;
    });
    const geoRows = Object.values(geoMap);
    const choropleth = {
      data: geoRows.length > 0
        ? [{
            type: "choropleth",
            locationmode: "ISO-3",
            locations: geoRows.map((r) => r.iso3),
            z: geoRows.map((r) => r[geoMetric] || 0),
            text: geoRows.map((r) => r.name || r.iso3),
            colorscale: "YlOrRd",
            colorbar: { title: geoMetric === "clients" ? "Clients" : "â‚¬" },
            hovertemplate: "%{text}<br>%{z:,.0f}<extra></extra>",
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: {
          text: geoMetric === "clients"
            ? "Clients by Country (count)"
            : "Clients by Country (Total Invoiced Gross â‚¬)",
          font: { size: 13 },
        },
        geo: { showcoastlines: true, showcountries: true, projection: { type: "natural earth" } },
        margin: { t: 40, l: 0, r: 0, b: 0 },
      },
    };

    return { topCustomers, choropleth };
  }, [fCli, cliMetric, topN, geoMetric]);

  // â”€â”€ Orders sub-tab charts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const ordersCharts = useMemo(() => {
    // Orders by month & status (stacked)
    const periods = [...new Set(fOrd.map((o) => monthOf(o.created_date)).filter(Boolean))].sort();
    const statuses = [...new Set(fOrd.map((o) => o.order_status).filter(Boolean))].sort();
    const ordByMonth = {
      data: periods.length > 0
        ? statuses.map((st, i) => ({
            type: "bar",
            name: st,
            x: periods,
            y: periods.map((p) =>
              fOrd.filter((o) => monthOf(o.created_date) === p && o.order_status === st)
                  .reduce((s, o) => s + (ordMetric === "count" ? 1 : (o.invoiced_gross || 0)), 0)
            ),
            marker: { color: colorFor(i) },
          }))
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        barmode: "stack",
        title: {
          text: ordMetric === "count" ? "Orders per Month â€” Count" : "Orders per Month â€” Invoiced Gross (â‚¬)",
          font: { size: 13 },
        },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: ordMetric === "count" ? "Anzahl" : "Bruttobetrag (â‚¬)", standoff: 8 } },
        legend: { orientation: "h", y: -0.25 },
      },
    };

    // Order status pie
    const pieMap = fOrd.reduce((acc, o) => {
      const k = o.order_status || "â€”";
      if (!acc[k]) acc[k] = { count: 0, invoiced_gross: 0 };
      acc[k].count += 1;
      acc[k].invoiced_gross += o.invoiced_gross || 0;
      return acc;
    }, {});
    const pieKeys = Object.keys(pieMap);
    const ordPieChart = {
      data: pieKeys.length > 0
        ? [{
            type: "pie",
            labels: pieKeys,
            values: pieKeys.map((k) => pieMap[k][ordPie]),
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
        title: { text: `Order Status Mix â€” ${ordPie === "count" ? "Count" : "Invoiced Gross"}`, font: { size: 13 } },
        showlegend: true,
        legend: { orientation: "h", y: -0.15, x: 0.5, xanchor: "center" },
        margin: { l: 20, r: 20, t: 40, b: 60 },
      },
    };

    // Order margin scatter (only rows with both invoiced_gross > 0 and post_cost_total > 0)
    const valid = fOrd.filter((o) => (o.invoiced_gross || 0) > 0 && (o.post_cost_total || 0) > 0);
    const byStatus = {};
    valid.forEach((o) => {
      const st = o.order_status || "â€”";
      if (!byStatus[st]) byStatus[st] = [];
      byStatus[st].push(o);
    });
    const scatterTraces = Object.entries(byStatus).map(([st, rows], i) => ({
      type: "scatter",
      mode: "markers",
      name: st,
      x: rows.map((o) => o.invoiced_gross),
      y: rows.map((o) => (o.invoiced_gross || 0) - (o.post_cost_total || 0)),
      text: rows.map((o) => o.order_nr || ""),
      marker: { color: colorFor(i), size: 6, opacity: 0.65 },
      hovertemplate: "Order %{text}<br>Gross: %{x:,.0f}<br>Margin: %{y:,.0f}<extra></extra>",
    }));
    const marginScatter = {
      data: scatterTraces.length > 0 ? scatterTraces : [{ type: "scatter", x: [], y: [] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Order Gross Margin vs Revenue", font: { size: 13 } },
        xaxis: { title: { text: "Bruttobetrag (â‚¬)" } },
        yaxis: { title: { text: "Bruttomarge (â‚¬)", standoff: 8 }, zeroline: true, zerolinecolor: "#f44336", zerolinewidth: 1 },
        legend: { orientation: "h", y: -0.2 },
      },
    };

    return { ordByMonth, ordPieChart, marginScatter };
  }, [fOrd, ordMetric, ordPie]);

  // â”€â”€ Projects sub-tab charts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const projectsCharts = useMemo(() => {
    // Projects by year & status
    const years = [...new Set(fPrj.map((p) => yearOf(p.created_date)).filter((y) => y != null))].sort();
    const pStatuses = [...new Set(fPrj.map((p) => p.project_status).filter(Boolean))];
    // Cap legend at ~12 statuses; group the rest into "Other" for readability since
    // the backend currently returns ~42 distinct values.
    const TOP_LEGEND = 12;
    const statusTotals = pStatuses.map((s) => ({
      s, n: fPrj.filter((p) => p.project_status === s).length,
    })).sort((a, b) => b.n - a.n);
    const topStatuses = statusTotals.slice(0, TOP_LEGEND).map((x) => x.s);
    const isTop = (s) => topStatuses.includes(s);
    const stackKeys = [...topStatuses, "Other"];
    const prjByYear = {
      data: years.length > 0
        ? stackKeys.map((st, i) => ({
            type: "bar",
            name: st,
            x: years.map(String),
            y: years.map((y) =>
              fPrj.filter((p) => yearOf(p.created_date) === y &&
                                 (st === "Other" ? !isTop(p.project_status) : p.project_status === st)).length
            ),
            marker: { color: colorFor(i) },
          }))
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        barmode: "stack",
        title: { text: "Projects Created per Year (by status)", font: { size: 13 } },
        xaxis: { title: { text: "Jahr" } },
        yaxis: { title: { text: "Anzahl Projekte", standoff: 8 } },
        legend: { orientation: "h", y: -0.25 },
      },
    };

    // Project status pie (top legend + Other)
    const pieKeys = stackKeys;
    const pieValues = pieKeys.map((st) =>
      fPrj.filter((p) => st === "Other" ? !isTop(p.project_status) : p.project_status === st).length
    );
    const prjPie = {
      data: pieKeys.length > 0 && pieValues.some((v) => v > 0)
        ? [{
            type: "pie",
            labels: pieKeys,
            values: pieValues,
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
        title: { text: "Project Status Distribution", font: { size: 13 } },
        showlegend: true,
        legend: { orientation: "h", y: -0.15, x: 0.5, xanchor: "center" },
        margin: { l: 20, r: 20, t: 40, b: 60 },
      },
    };

    // Top 20 customers by project count
    const byCust = {};
    fPrj.forEach((p) => {
      const k = p.customer_name || `Cus #${p.customer_id}`;
      byCust[k] = (byCust[k] || 0) + 1;
    });
    const topCustProj = Object.entries(byCust)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 20)
      .reverse();
    const topCustomersPrj = {
      data: topCustProj.length > 0
        ? [{
            type: "bar", orientation: "h",
            x: topCustProj.map(([, v]) => v),
            y: topCustProj.map(([k]) => k),
            marker: { color: "#1976d2" },
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Top 20 Customers by Project Count", font: { size: 13 } },
        margin: { l: 200, r: 30, t: 40, b: 40 },
        xaxis: { title: { text: "Projekte" } },
      },
    };

    return { prjByYear, prjPie, topCustomersPrj };
  }, [fPrj]);

  // Sortable customer table state
  const [cliSortCol, setCliSortCol] = useState("total_invoiced_gross");
  const [cliSortAsc, setCliSortAsc] = useState(false);
  const sortedCli = useMemo(() => [...fCli].sort((a, b) => {
    const va = a[cliSortCol] ?? "";
    const vb = b[cliSortCol] ?? "";
    if (typeof va === "number" && typeof vb === "number") return cliSortAsc ? va - vb : vb - va;
    return cliSortAsc ? String(va).localeCompare(String(vb)) : String(vb).localeCompare(String(va));
  }), [fCli, cliSortCol, cliSortAsc]);

  // Only block the whole page when nothing has arrived yet (cold load, no cache).
  // Otherwise we render the shell and let each sub-tab show its own state.
  const allEmpty = clients.length === 0 && orders.length === 0 && projects.length === 0;
  const allLoading = load.clients && load.orders && load.projects;
  if (allEmpty && allLoading) return (
    <Box sx={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", p: 4, gap: 1 }}>
      <CircularProgress />
      <Typography variant="caption" color="textSecondary">Fetching Ahrenfeld Bauservice dataâ€¦</Typography>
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
          <Grid key={k.label} size={{ xs: 6, sm: 4, md: 12 / 5 }}>
            <Card variant="outlined" sx={KPI_CARD_SX}>
              <CardContent sx={KPI_CONTENT_SX}>
                <Typography variant="caption" color="textSecondary" align="center">{k.label}</Typography>
                <Typography variant="h6" align="center" fontWeight="bold">{k.value}</Typography>
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>

      {/* â”€â”€â”€ Section 1: Customers â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mt: 1, mb: 1, fontWeight: 600 }}>
        ðŸ‘¤ Customers
      </Typography>
      {load.clients && clients.length === 0 && (
        <InlineLoader label="Loading customers â€” the /clients/ aggregate is heavy and may take 1â€“3 minutes. Orders & Projects sections below are already usable." />
      )}
      {(clients.length > 0 || !load.clients) && (
        <Box>
          <Paper variant="outlined" sx={{ p: 1, mb: 1 }}>
            <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
              <ToggleButtonGroup
                size="small" exclusive value={cliMetric}
                onChange={(_, v) => v && setCliMetric(v)}
              >
                <ToggleButton value="total_invoiced_gross" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Invoiced Gross</ToggleButton>
                <ToggleButton value="total_invoiced_net"   sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Invoiced Net</ToggleButton>
                <ToggleButton value="total_cost"           sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Total Cost</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Box sx={{ height: Math.max(380, (topN || 20) * 22) }}>
              <Plot data={customersCharts.topCustomers.data} layout={customersCharts.topCustomers.layout}
                config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
            </Box>
          </Paper>

          <Paper variant="outlined" sx={{ p: 1, mb: 1 }}>
            <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
              <ToggleButtonGroup
                size="small" exclusive value={geoMetric}
                onChange={(_, v) => v && setGeoMetric(v)}
              >
                <ToggleButton value="total_invoiced_gross" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Invoiced Gross</ToggleButton>
                <ToggleButton value="clients"              sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Client Count</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Box sx={{ height: 380 }}>
              <Plot data={customersCharts.choropleth.data} layout={customersCharts.choropleth.layout}
                config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
            </Box>
          </Paper>

          {/* Customer table */}
          <Accordion disableGutters elevation={0} sx={{ mt: 1, "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
              <Typography variant="subtitle2">Customer Table ({fCli.length} customers)</Typography>
            </AccordionSummary>
            <AccordionDetails sx={{ p: 1 }}>
              <Box sx={{ display: "flex", gap: 1, mb: 1, alignItems: "center" }}>
                <TextField
                  select size="small" label="Sort by" value={cliSortCol}
                  onChange={(e) => setCliSortCol(e.target.value)}
                  sx={{ width: 200 }}
                >
                  <MenuItem value="customer_name">Customer</MenuItem>
                  <MenuItem value="country_name">Country</MenuItem>
                  <MenuItem value="order_count">Order Count</MenuItem>
                  <MenuItem value="project_count">Project Count</MenuItem>
                  <MenuItem value="total_invoiced_gross">Invoiced Gross (â‚¬)</MenuItem>
                  <MenuItem value="total_invoiced_net">Invoiced Net (â‚¬)</MenuItem>
                  <MenuItem value="total_cost">Total Cost (â‚¬)</MenuItem>
                </TextField>
                <ToggleButtonGroup
                  size="small" exclusive
                  value={cliSortAsc ? "asc" : "desc"}
                  onChange={(_, v) => v && setCliSortAsc(v === "asc")}
                >
                  <ToggleButton value="asc"  sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Asc</ToggleButton>
                  <ToggleButton value="desc" sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Desc</ToggleButton>
                </ToggleButtonGroup>
              </Box>
              <TableContainer sx={{ maxHeight: 360 }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      {["Customer", "Country", "City", "Orders", "Projects", "Invoiced Gross (â‚¬)", "Invoiced Net (â‚¬)", "Total Cost (â‚¬)"].map((h) => (
                        <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>{h}</TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {sortedCli.slice(0, 500).map((c, idx) => (
                      <TableRow key={idx} hover>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{c.customer_name || "â€”"}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{c.country_name  || "â€”"}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{c.city          || "â€”"}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{c.order_count   ?? 0}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem" }}>{c.project_count ?? 0}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(c.total_invoiced_gross)}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(c.total_invoiced_net)}</TableCell>
                        <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(c.total_cost)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
              {sortedCli.length > 500 && (
                <Typography variant="caption" color="textSecondary" sx={{ mt: 0.5, display: "block" }}>
                  Showing first 500 of {sortedCli.length} customers â€” narrow filters or sort to find specific entries.
                </Typography>
              )}
            </AccordionDetails>
          </Accordion>
        </Box>
      )}

      {/* â”€â”€â”€ Section 2: Orders â”€â”€â”€ */}
      <Divider sx={{ my: 3 }} />
      <Typography variant="h6" sx={{ mb: 1, fontWeight: 600 }}>
        ðŸ“‹ Orders ({load.orders ? "â€¦" : fOrd.length.toLocaleString()})
      </Typography>
      {load.orders && orders.length === 0 && (
        <InlineLoader label="Loading ordersâ€¦" />
      )}
      {(orders.length > 0 || !load.orders) && (
        <Box>
          <Grid container spacing={1}>
            <Grid size={{ xs: 12, md: 7 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360 }}>
                <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
                  <ToggleButtonGroup
                    size="small" exclusive value={ordMetric}
                    onChange={(_, v) => v && setOrdMetric(v)}
                  >
                    <ToggleButton value="count"          sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Count</ToggleButton>
                    <ToggleButton value="invoiced_gross" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Invoiced Gross (â‚¬)</ToggleButton>
                  </ToggleButtonGroup>
                </Box>
                <Box sx={{ height: "calc(100% - 36px)" }}>
                  <Plot data={ordersCharts.ordByMonth.data} layout={ordersCharts.ordByMonth.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Box>
              </Paper>
            </Grid>
            <Grid size={{ xs: 12, md: 5 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360 }}>
                <Box sx={{ display: "flex", justifyContent: "flex-end", mb: 0.5 }}>
                  <ToggleButtonGroup
                    size="small" exclusive value={ordPie}
                    onChange={(_, v) => v && setOrdPie(v)}
                  >
                    <ToggleButton value="count"          sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Count</ToggleButton>
                    <ToggleButton value="invoiced_gross" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Gross (â‚¬)</ToggleButton>
                  </ToggleButtonGroup>
                </Box>
                <Box sx={{ height: "calc(100% - 36px)" }}>
                  <Plot data={ordersCharts.ordPieChart.data} layout={ordersCharts.ordPieChart.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Box>
              </Paper>
            </Grid>
            <Grid size={{ xs: 12 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 380 }}>
                <Plot data={ordersCharts.marginScatter.data} layout={ordersCharts.marginScatter.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Paper>
            </Grid>
          </Grid>

          <Accordion disableGutters elevation={0} sx={{ mt: 2, "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
              <Typography variant="subtitle2">Orders Table ({fOrd.length} orders)</Typography>
            </AccordionSummary>
            <AccordionDetails sx={{ p: 1 }}>
              <TableContainer sx={{ maxHeight: 360 }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      {["Order Nr", "Order Name", "Status", "Created", "Invoiced Gross (â‚¬)", "Invoiced Net (â‚¬)", "Post Cost (â‚¬)", "Margin (â‚¬)"].map((h) => (
                        <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>{h}</TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {[...fOrd]
                      .sort((a, b) => (b.invoiced_gross || 0) - (a.invoiced_gross || 0))
                      .slice(0, 500)
                      .map((o, idx) => {
                        const margin = (o.invoiced_gross || 0) - (o.post_cost_total || 0);
                        return (
                          <TableRow key={idx} hover>
                            <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{o.order_nr || "â€”"}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem" }}>{o.order_name || "â€”"}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem" }}>{o.order_status || "â€”"}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem" }}>{o.created_date || "â€”"}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(o.invoiced_gross)}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(o.invoiced_net)}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(o.post_cost_total)}</TableCell>
                            <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap", color: margin < 0 ? "error.main" : "inherit" }}>
                              {fmtEur(margin)}
                            </TableCell>
                          </TableRow>
                        );
                      })}
                  </TableBody>
                </Table>
              </TableContainer>
              {fOrd.length > 500 && (
                <Typography variant="caption" color="textSecondary" sx={{ mt: 0.5, display: "block" }}>
                  Showing first 500 of {fOrd.length} orders sorted by invoiced gross.
                </Typography>
              )}
            </AccordionDetails>
          </Accordion>
        </Box>
      )}

      {/* â”€â”€â”€ Section 3: Projects â”€â”€â”€ */}
      <Divider sx={{ my: 3 }} />
      <Typography variant="h6" sx={{ mb: 1, fontWeight: 600 }}>
        ðŸ—‚ï¸ Projects ({load.projects ? "â€¦" : fPrj.length.toLocaleString()})
      </Typography>
      {load.projects && projects.length === 0 && (
        <InlineLoader label="Loading projectsâ€¦" />
      )}
      {(projects.length > 0 || !load.projects) && (
        <Box>
          <Grid container spacing={1}>
            <Grid size={{ xs: 12, md: 7 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360 }}>
                <Plot data={projectsCharts.prjByYear.data} layout={projectsCharts.prjByYear.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Paper>
            </Grid>
            <Grid size={{ xs: 12, md: 5 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360 }}>
                <Plot data={projectsCharts.prjPie.data} layout={projectsCharts.prjPie.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Paper>
            </Grid>
            <Grid size={{ xs: 12 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 480 }}>
                <Plot data={projectsCharts.topCustomersPrj.data} layout={projectsCharts.topCustomersPrj.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Paper>
            </Grid>
          </Grid>

          <Accordion disableGutters elevation={0} sx={{ mt: 2, "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
              <Typography variant="subtitle2">Projects Table ({fPrj.length} projects)</Typography>
            </AccordionSummary>
            <AccordionDetails sx={{ p: 1 }}>
              <TableContainer sx={{ maxHeight: 360 }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      {["Project Nr", "Project Name", "Customer", "Status", "Created"].map((h) => (
                        <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>{h}</TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {[...fPrj]
                      .sort((a, b) => String(b.created_date || "").localeCompare(String(a.created_date || "")))
                      .slice(0, 500)
                      .map((p, idx) => (
                        <TableRow key={idx} hover>
                          <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{p.project_nr || "â€”"}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{p.project_name || "â€”"}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{p.customer_name || "â€”"}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{p.project_status || "â€”"}</TableCell>
                          <TableCell sx={{ fontSize: "0.72rem" }}>{p.created_date || "â€”"}</TableCell>
                        </TableRow>
                      ))}
                  </TableBody>
                </Table>
              </TableContainer>
              {fPrj.length > 500 && (
                <Typography variant="caption" color="textSecondary" sx={{ mt: 0.5, display: "block" }}>
                  Showing first 500 of {fPrj.length} projects sorted by created date.
                </Typography>
              )}
            </AccordionDetails>
          </Accordion>
        </Box>
      )}
    </Box>
  );
};

export default BICBClientsTab;
