import React, { useEffect, useState, useMemo } from "react";
import {
  Alert, Box, CircularProgress, Divider, Grid, Paper, Typography,
} from "@mui/material";
import { Plot } from "../../../plot";
import { biClientCApi } from "../../../api";
import { PLOT_CONFIG, LAYOUT_BASE } from "../biUtils";

const BICCFinanceTab = ({ filters, onOptionsReady }) => {
  const [rows,    setRows]    = useState([]);
  const [loading, setLoading] = useState(true);
  const [error,   setError]   = useState("");

  useEffect(() => {
    biClientCApi.get("/finance/raw")
      .then((res) => {
        const data = res.data || [];
        setRows(data);
        const years = data.map((r) => {
          const d = new Date(r.BUCHUNGSDA);
          return isNaN(d) ? null : d.getFullYear();
        }).filter(Boolean);
        onOptionsReady({
          yearMin: years.length ? Math.min(...years) : 2018,
          yearMax: years.length ? Math.max(...years) : new Date().getFullYear(),
          statuses: [],
        });
      })
      .catch(() => setError("Falkner Haustechnik BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const charts = useMemo(() => {
    if (!rows.length) return null;

    // ── Chart 1: Payment delay per invoice (RNUMMER vs difference_FAELLIG_LASTPAYDATE) ──
    const invDelay = {
      data: [{
        type: "bar",
        x: rows.map((r) => String(r.RNUMMER)),
        y: rows.map((r) => r.difference_FAELLIG_LASTPAYDATE),
        customdata: rows.map((r) => [r.BUCHUNGSDA, r.difference_FAELLIG_LASTPAYDATE, r.RNUMMER]),
        hovertemplate:
          "Rechnungsnummer: %{x}<br>" +
          "Buchungsdatum: %{customdata[0]}<br>" +
          "Zahldauer: %{y} Tage<extra></extra>",
        marker: { color: "#1976d2" },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Zahldauer pro Rechnung (difference_FAELLIG_LASTPAYDATE)", font: { size: 13 } },
        xaxis: { title: "Rechnungsnummer", tickangle: -45, type: "category" },
        yaxis: { title: "Anzahl Tage" },
      },
    };

    // ── Chart 2: Frequency distribution of difference_FAELLIG_LASTPAYDATE ──
    const diffCounts = {};
    rows.forEach((r) => {
      const d = r.difference_FAELLIG_LASTPAYDATE;
      if (d != null) diffCounts[d] = (diffCounts[d] || 0) + 1;
    });
    const sortedDays = Object.keys(diffCounts).map(Number).sort((a, b) => a - b);
    const freqDist = {
      data: [{
        type: "bar",
        x: sortedDays,
        y: sortedDays.map((d) => diffCounts[d]),
        marker: { color: "#1976d2" },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Häufigkeitsverteilung der Zahldauer über alle Kunden", font: { size: 13 } },
        xaxis: { title: "Anzahl Tage" },
        yaxis: { title: "Häufigkeit" },
      },
    };

    // ── Charts 3 & 4: Projects per customer (invoice count) ──
    const custCount = {};
    rows.forEach((r) => { custCount[r.KUNDENNR] = (custCount[r.KUNDENNR] || 0) + 1; });
    // Sort descending by count (matching pandas value_counts behaviour)
    const custCountSorted = Object.entries(custCount).sort((a, b) => b[1] - a[1]);
    const custLabels  = custCountSorted.map(([k]) => k);
    const custCounts  = custCountSorted.map(([, v]) => v);

    const projBar = {
      data: [{
        type: "bar",
        x: custLabels,
        y: custCounts,
        marker: { color: "#1976d2" },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Anzahl Projekte pro Kunde", font: { size: 13 } },
        xaxis: { title: "Kundennummer", type: "category", tickangle: -45 },
        yaxis: { title: "Anzahl Projekte" },
      },
    };

    const projTree = {
      data: [{
        type: "treemap",
        ids:    custLabels,
        labels: custLabels,
        parents: custLabels.map(() => ""),
        values: custCounts,
        textinfo: "label+value",
        hovertemplate: "Kunde %{label}<br>%{value} Projekte<extra></extra>",
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Projekte pro Kunden", font: { size: 13 } },
        margin: { t: 50, l: 25, r: 25, b: 25 },
      },
    };

    // ── Charts 5 & 6: Betrag per customer ──
    // Chart 5: all rows stacked (px.bar with all rows = effectively sum per customer)
    const custBetrag = {};
    rows.forEach((r) => {
      custBetrag[r.KUNDENNR] = (custBetrag[r.KUNDENNR] || 0) + (r.BETRAG || 0);
    });
    // Keep order matching custCountSorted for visual consistency
    const betragLabels = custLabels;
    const betragVals   = betragLabels.map((k) => custBetrag[k] || 0);

    const betragBar = {
      data: [{
        type: "bar",
        x: betragLabels,
        y: betragVals,
        marker: { color: "#1976d2" },
        hovertemplate: "Kunde %{x}<br>%{y:,.0f} €<extra></extra>",
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Umsatz pro Kunde (€)", font: { size: 13 } },
        xaxis: { title: "Kundennummer", type: "category", tickangle: -45 },
        yaxis: { title: "Betrag (€)" },
      },
    };

    // Treemap with Anzahl Projekte in hover
    const betragTree = {
      data: [{
        type: "treemap",
        ids:    betragLabels,
        labels: betragLabels,
        parents: betragLabels.map(() => ""),
        values: betragVals,
        customdata: betragLabels.map((k) => custCount[k] || 0),
        textinfo: "label+value",
        hovertemplate:
          "Kunde %{label}<br>" +
          "Umsatz: %{value:,.0f} €<br>" +
          "Projekte: %{customdata}<extra></extra>",
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Umsatz pro Kunden", font: { size: 13 } },
        margin: { t: 50, l: 25, r: 25, b: 25 },
      },
    };

    return { invDelay, freqDist, projBar, projTree, betragBar, betragTree };
  }, [rows]);

  if (loading) return (
    <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
      <CircularProgress />
    </Box>
  );

  if (error) return (
    <Box sx={{ p: 2 }}>
      <Alert severity="warning">{error}</Alert>
    </Box>
  );

  if (!charts) return (
    <Box sx={{ p: 2 }}>
      <Alert severity="info">Keine Daten verfügbar.</Alert>
    </Box>
  );

  const ChartPaper = ({ chart, height = 380 }) => (
    <Paper variant="outlined" sx={{ p: 1, height }}>
      <Plot
        data={chart.data}
        layout={chart.layout}
        config={PLOT_CONFIG}
        style={{ width: "100%", height: "100%" }}
        useResizeHandler
      />
    </Paper>
  );

  return (
    <Box sx={{ p: 1 }}>
      <Typography variant="caption" color="textSecondary" sx={{ mb: 1, display: "block" }}>
        {rows.length} Rechnungen · Falkner Haustechnik
      </Typography>

      {/* 1. Payment delay per invoice */}
      <ChartPaper chart={charts.invDelay} height={360} />

      <Divider sx={{ my: 1.5 }} />

      {/* 2. Frequency distribution of payment delay */}
      <ChartPaper chart={charts.freqDist} height={340} />

      <Divider sx={{ my: 1.5 }} />

      {/* 3 & 4: Projects per customer */}
      <Grid container spacing={1}>
        <Grid size={{ xs: 12, md: 6 }}>
          <ChartPaper chart={charts.projBar} height={360} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <ChartPaper chart={charts.projTree} height={360} />
        </Grid>
      </Grid>

      <Divider sx={{ my: 1.5 }} />

      {/* 5 & 6: Revenue per customer */}
      <Grid container spacing={1}>
        <Grid size={{ xs: 12, md: 6 }}>
          <ChartPaper chart={charts.betragBar} height={360} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <ChartPaper chart={charts.betragTree} height={360} />
        </Grid>
      </Grid>
    </Box>
  );
};

export default BICCFinanceTab;
