import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Grid, Paper,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import { PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX, CUR_YEAR } from "./biUtils";

const BISalesTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [clients, setClients] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState("");
  const [tableSearch, setTableSearch] = useState("");

  useEffect(() => {
    setLoading(true);
    biServiceApi
      .get("/clients/?fetchProjects=true")
      .then((res) => {
        const raw = (res.data || []).map((c) => {
          const projs = (c.projects || []).map((p) => ({
            ...p,
            _year:    parseInt(String(p.startDate || "").slice(0, 4)) || null,
            _paid:    +(p.total_paid  || 0),
            _billed:  +(p.total_cost  || 0),
          }));
          const paid       = projs.reduce((s, p) => s + p._paid, 0);
          const billed     = projs.reduce((s, p) => s + p._billed, 0);
          return {
            ...c,
            _projects:    projs,
            _paid:        paid,
            _billed:      billed,
            _outstanding: billed - paid,
            _numProj:     projs.length,
            _recurring:   projs.length > 1,
            _collRate:    billed > 0 ? (paid / billed) * 100 : 0,
          };
        });
        setClients(raw);

        const countries = [...new Set(raw.map((c) => c.country).filter(Boolean))].sort();
        const allYears  = raw.flatMap((c) => c._projects.map((p) => p._year).filter(Boolean));
        onOptionsReady({
          countries,
          yearMin: allYears.length ? Math.min(...allYears) : 2010,
          yearMax: allYears.length ? Math.max(...allYears) : CUR_YEAR,
        });
      })
      .catch(() => setError("BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, countries: fCountries, custType, minRevenue, minProjects, topN,
          sortMetric = "Total Paid (€)", trendAgg = "Summe", trendChartType = "Linie",
          countryMetric = "paid" } = filters;

  const filtered = useMemo(() => {
    return clients
      .filter((c) => {
        if (fCountries.length > 0 && !fCountries.includes(c.country)) return false;
        if (custType === "recurring" && !c._recurring) return false;
        if (custType === "new" && c._recurring) return false;
        if (c._paid < minRevenue) return false;
        if (c._numProj < minProjects) return false;
        return true;
      })
      .map((c) => {
        const fp = c._projects.filter(
          (p) => p._year == null || (p._year >= yearRange[0] && p._year <= yearRange[1])
        );
        return { ...c, _fProjects: fp };
      });
  }, [clients, fCountries, custType, minRevenue, minProjects, yearRange]);

  const kpis = useMemo(() => {
    const totalRev   = filtered.reduce((s, c) => s + c._paid, 0);
    const totalBill  = filtered.reduce((s, c) => s + c._billed, 0);
    const outstanding = totalBill - totalRev;
    const newCount   = filtered.filter((c) => !c._recurring).length;
    const recCount   = filtered.filter((c) => c._recurring).length;

    return [
      { label: t("biTotalRevenue"),       value: fmtEur(totalRev) },
      { label: "Gesamt abgerechnet",      value: fmtEur(totalBill) },
      { label: t("biOutstanding"),        value: fmtEur(outstanding) },
      { label: "Neu / Wiederkehrend",     value: `${newCount} / ${recCount}` },
    ];
  }, [filtered, t]);

  const charts = useMemo(() => {
    const empty = { data: [{ type: "bar", x: ["—"], y: [0] }], layout: { ...LAYOUT_BASE } };

    if (filtered.length === 0) {
      return { topClients: empty, flopClients: empty, trend: empty, byCountry: empty, revPie: empty, collRate: empty };
    }

    // Sort clients for top/flop by configurable sortMetric
    const smColMap = { "Total Paid (€)": "_paid", "Total Billed (€)": "_billed", "Outstanding (€)": "_outstanding", "# Projects": "_numProj" };
    const smYFnMap = { "Total Paid (€)": (c) => c._paid, "Total Billed (€)": (c) => c._billed, "Outstanding (€)": (c) => c._outstanding, "# Projects": (c) => c._numProj };
    const smCol  = smColMap[sortMetric] || "_paid";
    const smYFn  = smYFnMap[sortMetric] || ((c) => c._paid);
    const smLabel = { "Total Paid (€)": "Umsatz (€)", "Total Billed (€)": "Abgerechnet (€)", "Outstanding (€)": "Ausstehend (€)", "# Projects": "Anzahl Projekte" }[sortMetric] || "Umsatz (€)";
    const sorted = [...filtered].sort((a, b) => b[smCol] - a[smCol]);
    const topN_  = sorted.slice(0, topN);
    const flopN_ = [...sorted].reverse().slice(0, topN);

    const typeTraces = (arr, yFn) => {
      const names = arr.map((c) => c.name || c.customer_id || "?");
      const rec = arr.filter((c) => c._recurring);
      const nw  = arr.filter((c) => !c._recurring);
      return {
        traces: [
          { type: "bar", name: t("biCustRecurring"), x: rec.map((c) => c.name || c.customer_id || "?"), y: rec.map(yFn), marker: { color: "#1976d2" } },
          { type: "bar", name: t("biCustNew"),       x: nw.map((c) => c.name || c.customer_id || "?"),  y: nw.map(yFn),  marker: { color: "#ff9800" } },
        ],
        categoryarray: names,
      };
    };

    // 1. Top N clients bar
    const { traces: topTraces, categoryarray: topOrder } = typeTraces(topN_, smYFn);
    const topClients = {
      data: topTraces,
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("salTopClients"), font: { size: 13 } },
        xaxis: { title: { text: "Kunde", standoff: 12 }, tickangle: -30, categoryorder: "array", categoryarray: topOrder, automargin: true },
        yaxis: { title: { text: smLabel, standoff: 8 } },
        showlegend: true, legend: { orientation: "h", y: -0.35 },
        margin: { ...LAYOUT_BASE.margin, b: 110 },
      },
    };

    // 2. Flop N clients bar
    const { traces: flopTraces, categoryarray: flopOrder } = typeTraces(flopN_, smYFn);
    const flopClients = {
      data: flopTraces,
      layout: {
        ...LAYOUT_BASE,
        title: { text: `Bottom ${topN} — ${t("salTopClients")}`, font: { size: 13 } },
        xaxis: { title: { text: "Kunde", standoff: 12 }, tickangle: -30, categoryorder: "array", categoryarray: flopOrder, automargin: true },
        yaxis: { title: { text: smLabel, standoff: 8 } },
        showlegend: true, legend: { orientation: "h", y: -0.35 },
        margin: { ...LAYOUT_BASE.margin, b: 110 },
      },
    };

    // 3. Revenue trend by year — configurable aggregation + chart type
    const trendRows = [];
    filtered.forEach((c) => c._fProjects.forEach((p) => {
      if (p._year) trendRows.push({ year: p._year, paid: p._paid || 0, billed: p._billed || 0 });
    }));
    const trendYearMap = {};
    trendRows.forEach((r) => {
      if (!trendYearMap[r.year]) trendYearMap[r.year] = { vals_paid: [], vals_billed: [] };
      trendYearMap[r.year].vals_paid.push(r.paid);
      trendYearMap[r.year].vals_billed.push(r.billed);
    });
    const aggFn = (vals) => {
      if (trendAgg === "Mittel") return vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : 0;
      if (trendAgg === "Anzahl") return vals.length;
      return vals.reduce((s, v) => s + v, 0);
    };
    const sortedYears = Object.keys(trendYearMap).map(Number).sort();
    const tType = trendChartType === "Balken" ? "bar" : "scatter";
    const tMode = trendChartType === "Linie" ? "lines+markers" : trendChartType === "Fläche" ? "lines" : undefined;
    const tFill = trendChartType === "Fläche" ? "tozeroy" : undefined;
    const trend = sortedYears.length > 0
      ? {
          data: [
            { type: tType, mode: tMode, fill: tFill, name: "Umsatz (€)",
              x: sortedYears, y: sortedYears.map((yr) => aggFn(trendYearMap[yr].vals_paid)),
              marker: { color: "#4caf50" }, line: { color: "#4caf50" } },
            { type: tType, mode: tMode, fill: tFill, name: "Abgerechnet (€)",
              x: sortedYears, y: sortedYears.map((yr) => aggFn(trendYearMap[yr].vals_billed)),
              marker: { color: "#1976d2" }, line: { color: "#1976d2" } },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("salRevenueTrend"), font: { size: 13 } },
            xaxis: { title: { text: "Jahr", standoff: 8 }, automargin: true },
            yaxis: { title: { text: "€", standoff: 8 } },
            legend: { orientation: "h", y: -0.2 },
            barmode: trendChartType === "Balken" ? "group" : undefined,
          },
        }
      : empty;

    // 4. Revenue by country bar — configurable metric
    const ctryMap = {};
    filtered.forEach((c) => {
      const ctry = c.country || "Unknown";
      if (!ctryMap[ctry]) ctryMap[ctry] = { paid: 0, billed: 0, clients: 0 };
      ctryMap[ctry].paid    += c._paid;
      ctryMap[ctry].billed  += c._billed;
      ctryMap[ctry].clients += 1;
    });
    const ctryMetricLabel = { paid: "Umsatz (€)", billed: "Abgerechnet (€)", clients: "Anzahl Kunden" }[countryMetric] || "Umsatz (€)";
    const ctryKeys = Object.keys(ctryMap).sort((a, b) => ctryMap[b][countryMetric] - ctryMap[a][countryMetric]);
    const byCountry = ctryKeys.length > 0
      ? {
          data: [{
            type: "bar", x: ctryKeys, y: ctryKeys.map((k) => ctryMap[k][countryMetric]),
            marker: { color: "#457B9D" },
          }],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("salByCountry"), font: { size: 13 } },
            xaxis: { title: { text: "Land", standoff: 12 }, tickangle: -30, automargin: true },
            yaxis: { title: { text: ctryMetricLabel, standoff: 8 } },
          },
        }
      : empty;

    // 5. New vs Recurring revenue pie
    const recRev = filtered.filter((c) => c._recurring).reduce((s, c) => s + c._paid, 0);
    const newRev = filtered.filter((c) => !c._recurring).reduce((s, c) => s + c._paid, 0);
    const revPie = {
      data: [{
        type: "pie",
        labels: [t("biCustRecurring"), t("biCustNew")],
        values: [recRev, newRev],
        hole: 0.3,
        marker: { colors: ["#1976d2", "#ff9800"] },
        textinfo: "percent+label+value",
      }],
      layout: { ...LAYOUT_BASE, title: { text: t("salRevPie"), font: { size: 13 } } },
    };

    // 6. Collection rate histogram — split by Recurring / New, overlay mode
    const recRates = filtered.filter((c) => c._recurring && c._collRate > 0).map((c) => c._collRate);
    const newRates = filtered.filter((c) => !c._recurring && c._collRate > 0).map((c) => c._collRate);
    const allRates = [...recRates, ...newRates];
    const medColl  = allRates.length
      ? [...allRates].sort((a, b) => a - b)[Math.floor(allRates.length / 2)]
      : null;
    const collRate = allRates.length > 0
      ? {
          data: [
            { type: "histogram", name: t("biCustRecurring"), x: recRates, nbinsx: 20, marker: { color: "rgba(25, 118, 210, 0.7)" } },
            { type: "histogram", name: t("biCustNew"),       x: newRates, nbinsx: 20, marker: { color: "rgba(255, 152, 0, 0.7)" } },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("salCollRate") + (medColl != null ? ` (Median: ${medColl.toFixed(1)}%)` : ""), font: { size: 13 } },
            xaxis: { title: { text: "Zahlungsquote (%)" } },
            yaxis: { title: { text: "Kunden", standoff: 8 } },
            barmode: "overlay",
            showlegend: true,
            legend: { orientation: "h", y: -0.3 },
            shapes: medColl != null ? [{
              type: "line", x0: medColl, x1: medColl, y0: 0, y1: 1, yref: "paper",
              line: { dash: "dash", color: "#555", width: 1.5 },
            }] : [],
          },
        }
      : empty;

    return { topClients, flopClients, trend, byCountry, revPie, collRate };
  }, [filtered, topN, sortMetric, trendAgg, trendChartType, countryMetric, t]);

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
            <Plot data={charts.topClients.data} layout={charts.topClients.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.flopClients.data} layout={charts.flopClients.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot data={charts.trend.data} layout={charts.trend.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.byCountry.data} layout={charts.byCountry.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.revPie.data} layout={charts.revPie.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot data={charts.collRate.data} layout={charts.collRate.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      <Accordion disableGutters elevation={0} sx={{ mt: 2, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography variant="subtitle2">📋 Alle Kunden</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 1 }}>
          <TextField
            size="small" label="Kundennamen suchen" variant="outlined" fullWidth sx={{ mb: 1 }}
            value={tableSearch} onChange={(e) => setTableSearch(e.target.value)}
          />
          <TableContainer sx={{ maxHeight: 400 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {["Kunde", "Land", "Stadt", "Projekte", "Abgerechnet (€)", "Bezahlt (€)", "Ausstehend (€)", "Typ", "Zahlungsquote (%)"].map((h) => (
                    <TableCell key={h} sx={{ fontWeight: 700, whiteSpace: "nowrap" }}>{h}</TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {filtered
                  .filter((c) => !tableSearch || (c.name || "").toLowerCase().includes(tableSearch.toLowerCase()))
                  .sort((a, b) => b._paid - a._paid)
                  .map((c, i) => (
                    <TableRow key={i} hover>
                      <TableCell>{c.name || c.customer_id}</TableCell>
                      <TableCell>{c.country}</TableCell>
                      <TableCell>{c.city}</TableCell>
                      <TableCell>{c._numProj}</TableCell>
                      <TableCell>{fmtEur(c._billed)}</TableCell>
                      <TableCell>{fmtEur(c._paid)}</TableCell>
                      <TableCell>{fmtEur(c._outstanding)}</TableCell>
                      <TableCell>{c._recurring ? "Wiederkehrend" : "Neu"}</TableCell>
                      <TableCell>{c._billed > 0 ? ((c._paid / c._billed) * 100).toFixed(1) : "—"}%</TableCell>
                    </TableRow>
                  ))}
              </TableBody>
            </Table>
          </TableContainer>
          <Typography variant="caption" sx={{ mt: 0.5, display: "block", color: "text.secondary" }}>
            {filtered.length.toLocaleString()} Kunden angezeigt
          </Typography>
        </AccordionDetails>
      </Accordion>
    </Box>
  );
};

export default BISalesTab;
