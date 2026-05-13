import React, { useEffect, useState, useMemo } from "react";
import {
  Alert, Box, Card, CardContent, CircularProgress, Grid, Paper, Typography,
} from "@mui/material";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import { PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX, CUR_YEAR } from "./biUtils";

const BISalesTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [clients, setClients] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState("");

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

  const { yearRange, countries: fCountries, custType, minRevenue, minProjects, topN } = filters;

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
      { label: t("biTotalRevenue"),  value: fmtEur(totalRev) },
      { label: t("biOutstanding"),   value: fmtEur(outstanding) },
      { label: t("biRecurringClients"), value: String(recCount) },
      { label: t("biCustNew"),       value: String(newCount) },
    ];
  }, [filtered, t]);

  const charts = useMemo(() => {
    const empty = { data: [{ type: "bar", x: ["—"], y: [0] }], layout: { ...LAYOUT_BASE } };

    if (filtered.length === 0) {
      return { topClients: empty, flopClients: empty, trend: empty, byCountry: empty, revPie: empty, collRate: empty };
    }

    // Sort clients for top/flop
    const sorted = [...filtered].sort((a, b) => b._paid - a._paid);
    const topN_  = sorted.slice(0, topN);
    const flopN_ = [...sorted].reverse().slice(0, topN);

    const clientColor = (c) => (c._recurring ? "#1976d2" : "#ff9800");

    // 1. Top N clients bar
    const topClients = {
      data: [{
        type: "bar",
        x: topN_.map((c) => c.name || c.customer_id || "?"),
        y: topN_.map((c) => c._paid),
        marker: { color: topN_.map(clientColor) },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("salTopClients"), font: { size: 13 } },
        xaxis: { tickangle: -30 },
        yaxis: { title: "€" },
      },
    };

    // 2. Flop N clients bar
    const flopClients = {
      data: [{
        type: "bar",
        x: flopN_.map((c) => c.name || c.customer_id || "?"),
        y: flopN_.map((c) => c._paid),
        marker: { color: flopN_.map(clientColor) },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: `Bottom ${topN} — ${t("salTopClients")}`, font: { size: 13 } },
        xaxis: { tickangle: -30 },
        yaxis: { title: "€" },
      },
    };

    // 3. Revenue trend by year
    const yearMap = {};
    filtered.forEach((c) => {
      c._fProjects.forEach((p) => {
        if (!p._year) return;
        if (!yearMap[p._year]) yearMap[p._year] = { paid: 0, billed: 0 };
        yearMap[p._year].paid   += p._paid;
        yearMap[p._year].billed += p._billed;
      });
    });
    const sortedYears = Object.keys(yearMap).map(Number).sort();
    const trend = sortedYears.length > 0
      ? {
          data: [
            {
              type: "scatter", mode: "lines+markers", name: "Revenue (€)",
              x: sortedYears, y: sortedYears.map((yr) => yearMap[yr].paid),
              line: { color: "#4caf50" },
            },
            {
              type: "scatter", mode: "lines+markers", name: "Billed (€)",
              x: sortedYears, y: sortedYears.map((yr) => yearMap[yr].billed),
              line: { color: "#1976d2" },
            },
          ],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("salRevenueTrend"), font: { size: 13 } },
            yaxis: { title: "€" },
            legend: { orientation: "h", y: -0.2 },
          },
        }
      : empty;

    // 4. Revenue by country bar
    const ctryMap = {};
    filtered.forEach((c) => {
      const ctry = c.country || "Unknown";
      if (!ctryMap[ctry]) ctryMap[ctry] = 0;
      ctryMap[ctry] += c._paid;
    });
    const ctryKeys = Object.keys(ctryMap).sort((a, b) => ctryMap[b] - ctryMap[a]);
    const byCountry = ctryKeys.length > 0
      ? {
          data: [{
            type: "bar",
            x: ctryKeys,
            y: ctryKeys.map((k) => ctryMap[k]),
            marker: { color: "#457B9D" },
          }],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("salByCountry"), font: { size: 13 } },
            yaxis: { title: "€" },
            xaxis: { tickangle: -30 },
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
        textinfo: "percent+label",
      }],
      layout: { ...LAYOUT_BASE, title: { text: t("salRevPie"), font: { size: 13 } } },
    };

    // 6. Collection rate histogram
    const collRates = filtered.filter((c) => c._collRate > 0).map((c) => c._collRate);
    const binSize = 5;
    const collBinMap = {};
    collRates.forEach((r) => {
      const bin = Math.min(Math.floor(r / binSize) * binSize, 95);
      collBinMap[bin] = (collBinMap[bin] || 0) + 1;
    });
    const collBins = Object.keys(collBinMap).map(Number).sort((a, b) => a - b);
    const medColl  = collRates.length
      ? [...collRates].sort((a, b) => a - b)[Math.floor(collRates.length / 2)]
      : null;
    const collRate = collBins.length > 0
      ? {
          data: [{
            type: "bar",
            x: collBins.map((b) => `${b}–${b + binSize}%`),
            y: collBins.map((b) => collBinMap[b]),
            marker: { color: "#1976d2" },
          }],
          layout: {
            ...LAYOUT_BASE,
            title: { text: t("salCollRate") + (medColl != null ? ` (Median: ${medColl.toFixed(1)}%)` : ""), font: { size: 13 } },
            xaxis: { title: "Collection Rate", tickangle: -45 },
            yaxis: { title: "Clients" },
          },
        }
      : empty;

    return { topClients, flopClients, trend, byCountry, revPie, collRate };
  }, [filtered, topN, t]);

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
    </Box>
  );
};

export default BISalesTab;
