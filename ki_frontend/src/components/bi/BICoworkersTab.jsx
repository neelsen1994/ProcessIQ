import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Grid, Paper,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import { PLOT_CONFIG, LAYOUT_BASE, KPI_CARD_SX, KPI_CONTENT_SX, CUR_YEAR } from "./biUtils";

const STATUS_COLORS = { PRODUCTIVE: "#4caf50", NOT_PRODUCTIVE: "#f44336" };

const BICoworkersTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [teams, setTeams]   = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]   = useState("");

  useEffect(() => {
    setLoading(true);
    biServiceApi
      .get("/coworker/teams")
      .then((res) => {
        const raw = (res.data || []).map((r) => ({
          ...r,
          performance:       r.performance        ?? 0,
          abscence:          r.abscence           ?? 0,
          sum_credit:        r.sum_credit         ?? 0,
          sum_used_realtime: r.sum_used_realtime  ?? 0,
          sum_debit:         r.sum_debit          ?? 0,
          members_count:
            Array.isArray(r.team_members) ? r.team_members.length : (r.team_size ?? 0),
        }));
        setTeams(raw);

        const teamNames = [...new Set(raw.map((r) => r.team_name).filter(Boolean))].sort();
        const statuses  = [...new Set(raw.map((r) => r.status).filter(Boolean))];
        const years     = raw.map((r) => r.year).filter(Boolean);
        onOptionsReady({
          teamNames,
          statuses,
          yearMin: years.length ? Math.min(...years) : 2010,
          yearMax: years.length ? Math.max(...years) : CUR_YEAR,
        });
      })
      .catch(() => setError("BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, teamNames: fTeams, months: fMonths, statuses: fStat,
          prodChartType = "Linie", heatmapMetric = "performance",
          compMetric = "performance", compAgg = "Mittel" } = filters;

  const filtered = useMemo(
    () =>
      teams.filter(
        (r) =>
          r.year >= yearRange[0] &&
          r.year <= yearRange[1] &&
          (fMonths.length === 0 || fMonths.includes(r.month)) &&
          (fTeams.length === 0 || fTeams.includes(r.team_name)) &&
          (fStat.length === 0 || fStat.includes(r.status))
      ),
    [teams, yearRange, fMonths, fTeams, fStat]
  );

  const kpis = useMemo(() => {
    if (filtered.length === 0) {
      return [
        { label: t("biAvgPerformance"),    value: "—" },
        { label: t("biAbsenceRate"),        value: "—" },
        { label: t("biUtilization"),        value: "—" },
        { label: t("biNonProductiveShare"), value: "—" },
      ];
    }
    const avgPerf    = (filtered.reduce((s, r) => s + r.performance, 0) / filtered.length) * 100;
    const sumAbsence = filtered.reduce((s, r) => s + r.abscence, 0);
    const sumSize    = filtered.reduce((s, r) => s + r.members_count, 0);
    const workdays   = 250 * Math.max(1, yearRange[1] - yearRange[0] + 1);
    const absRate    = sumSize > 0 ? (sumAbsence / (workdays * sumSize)) * 100 : 0;
    const sumCredit  = filtered.reduce((s, r) => s + r.sum_credit, 0);
    const sumUsed    = filtered.reduce((s, r) => s + r.sum_used_realtime, 0);
    const util       = sumUsed > 0 ? Math.min(100, (sumCredit / sumUsed) * 100) : 0;
    const nonprod    = filtered.filter((r) => r.status === "NOT_PRODUCTIVE").length;
    const nonprodPct = (nonprod / filtered.length) * 100;

    return [
      { label: t("biAvgPerformance"),    value: `${avgPerf.toFixed(1)}%` },
      { label: t("biAbsenceRate"),        value: `${absRate.toFixed(2)}%` },
      { label: t("biUtilization"),        value: `${util.toFixed(1)}%` },
      { label: t("biNonProductiveShare"), value: `${nonprodPct.toFixed(1)}%` },
    ];
  }, [filtered, yearRange, t]);

  const charts = useMemo(() => {
    if (filtered.length === 0) {
      const empty = { data: [{ type: "bar", x: ["—"], y: [0] }], layout: { ...LAYOUT_BASE } };
      return { productivity: empty, prodPie: empty, npTrend: empty, heatmap: empty, absence: empty, comparison: empty };
    }

    // 1. Productivity line/area/bar: performance % per period per team
    const periodMap = {};
    filtered.forEach((r) => {
      const period = `${r.year}-${String(r.month).padStart(2, "0")}`;
      const team   = r.team_name || "Unknown";
      if (!periodMap[team]) periodMap[team] = {};
      if (!periodMap[team][period]) periodMap[team][period] = { sum: 0, cnt: 0 };
      periodMap[team][period].sum += r.performance;
      periodMap[team][period].cnt += 1;
    });
    const allPeriods = [...new Set(filtered.map((r) => `${r.year}-${String(r.month).padStart(2, "0")}`))].sort();
    const pType = prodChartType === "Balken" ? "bar" : "scatter";
    const pMode = prodChartType === "Linie" ? "lines+markers" : prodChartType === "Fläche" ? "lines" : undefined;
    const pFill = prodChartType === "Fläche" ? "tozeroy" : undefined;
    const prodTraces = Object.keys(periodMap).map((team) => ({
      type: pType, mode: pMode, fill: pFill,
      name: team,
      x: allPeriods,
      y: allPeriods.map((p) => {
        const d = periodMap[team][p];
        return d ? +((d.sum / d.cnt) * 100).toFixed(1) : null;
      }),
      connectgaps: true,
    }));
    const productivity = {
      data: prodTraces,
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cowProductivity"), font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45 , automargin: true },
        yaxis: { title: { text: "Leistung (%)", standoff: 8 } },
        legend: { orientation: "v", yanchor: "top", y: 1, xanchor: "left", x: 1.02, bgcolor: "rgba(255,255,255,0.8)", bordercolor: "#e0e0e0", borderwidth: 1 },
        margin: { ...LAYOUT_BASE.margin, r: 150 },
      },
    };

    // 2. Productive vs Non-Productive pie
    const statusCounts = filtered.reduce((acc, r) => {
      acc[r.status || "UNKNOWN"] = (acc[r.status || "UNKNOWN"] || 0) + 1;
      return acc;
    }, {});
    const prodPie = {
      data: [{
        type: "pie",
        labels: Object.keys(statusCounts),
        values: Object.values(statusCounts),
        hole: 0.35,
        marker: { colors: Object.keys(statusCounts).map((s) => STATUS_COLORS[s] || "#888") },
        textinfo: "percent+label+value",
      }],
      layout: { ...LAYOUT_BASE, title: { text: t("cowProdPie"), font: { size: 13 } } },
    };

    // Non-productive % trend over time
    const npMap = {};
    filtered.forEach((r) => {
      const period = `${r.year}-${String(r.month).padStart(2, "0")}`;
      if (!npMap[period]) npMap[period] = { total: 0, nonprod: 0 };
      npMap[period].total += 1;
      if (r.status === "NOT_PRODUCTIVE") npMap[period].nonprod += 1;
    });
    const npPeriods = Object.keys(npMap).sort();
    const npTrend = {
      data: [{
        type: "scatter", mode: "lines+markers",
        name: t("cowNpTrend"),
        x: npPeriods,
        y: npPeriods.map((p) => npMap[p].total > 0 ? +((npMap[p].nonprod / npMap[p].total) * 100).toFixed(2) : 0),
        line: { color: "#f44336" },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cowNpTrend"), font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45 , automargin: true },
        yaxis: { title: { text: "Unproduktiv (%)", standoff: 8 }, range: [0, 100] },
        showlegend: false,
      },
    };

    // 3. Heatmap: team × period (configurable metric)
    const teamNames  = [...new Set(filtered.map((r) => r.team_name || "Unknown"))].sort();
    const hmPeriods  = [...new Set(filtered.map((r) => `${r.year}-${String(r.month).padStart(2, "0")}`))].sort();
    const hmAgg = {};
    filtered.forEach((r) => {
      const t2  = r.team_name || "Unknown";
      const per = `${r.year}-${String(r.month).padStart(2, "0")}`;
      const key = `${t2}||${per}`;
      if (!hmAgg[key]) hmAgg[key] = { sum: 0, cnt: 0 };
      const raw = r[heatmapMetric] ?? 0;
      hmAgg[key].sum += raw;
      hmAgg[key].cnt += 1;
    });
    const isPerf = heatmapMetric === "performance";
    const hmZ = teamNames.map((tn) =>
      hmPeriods.map((p) => {
        const d = hmAgg[`${tn}||${p}`];
        if (!d) return 0;
        const v = d.sum / d.cnt;
        return +( isPerf ? (v * 100) : v ).toFixed(1);
      })
    );
    const heatmap = {
      data: [{ type: "heatmap", x: hmPeriods, y: teamNames, z: hmZ, colorscale: "RdYlGn" }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cowHeatmap"), font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45 , automargin: true },
        yaxis: { title: { text: "Team", standoff: 8 } },
      },
    };

    // 4. Absence line per team
    const absMap = {};
    filtered.forEach((r) => {
      const period = `${r.year}-${String(r.month).padStart(2, "0")}`;
      const team   = r.team_name || "Unknown";
      if (!absMap[team]) absMap[team] = {};
      if (!absMap[team][period]) absMap[team][period] = { sum: 0, cnt: 0 };
      absMap[team][period].sum += r.abscence;
      absMap[team][period].cnt += 1;
    });
    const absTraces = Object.keys(absMap).map((team) => ({
      type: "scatter",
      mode: "lines+markers",
      name: team,
      x: allPeriods,
      y: allPeriods.map((p) => {
        const d = absMap[team][p];
        return d ? +((d.sum / d.cnt) * 100).toFixed(2) : null;
      }),
      connectgaps: true,
    }));
    const absence = {
      data: absTraces,
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cowAbsence"), font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45 , automargin: true },
        yaxis: { title: { text: "Abwesenheit (%)", standoff: 8 } },
        legend: { orientation: "v", yanchor: "top", y: 1, xanchor: "left", x: 1.02, bgcolor: "rgba(255,255,255,0.8)", bordercolor: "#e0e0e0", borderwidth: 1 },
        margin: { ...LAYOUT_BASE.margin, r: 150 },
      },
    };

    // 5. Team comparison bar (configurable metric + aggregation)
    const aggFnLabel = { "Mittel": "mean", "Summe": "sum", "Max": "max", "Min": "min" };
    const cAgg = aggFnLabel[compAgg] || "mean";
    const compMap = {};
    filtered.forEach((r) => {
      const team = r.team_name || "Unknown";
      const val  = r[compMetric] ?? 0;
      if (!compMap[team]) compMap[team] = { vals: [] };
      compMap[team].vals.push(val);
    });
    const aggValue = (vals) => {
      if (cAgg === "sum")  return vals.reduce((s, v) => s + v, 0);
      if (cAgg === "max")  return Math.max(...vals);
      if (cAgg === "min")  return Math.min(...vals);
      return vals.reduce((s, v) => s + v, 0) / vals.length;
    };
    const isCompPerf = compMetric === "performance";
    const compTeams = Object.keys(compMap).sort((a, b) =>
      aggValue(compMap[b].vals) - aggValue(compMap[a].vals)
    );
    const compValues = compTeams.map((tn) => {
      const v = aggValue(compMap[tn].vals);
      return +(isCompPerf ? v * 100 : v).toFixed(1);
    });
    const compYLabel = {
      performance: "Ø Leistung (%)", abscence: "Abwesenheit",
      sum_credit: "Gutschrift (€)", sum_used_realtime: "Echtzeit genutzt",
      members_count: "Teamgröße",
    }[compMetric] || compMetric;
    const comparison = {
      data: [{
        type: "bar", x: compTeams, y: compValues,
        marker: { color: compValues, colorscale: "Turbo", showscale: false },
      }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cowComparison"), font: { size: 13 } },
        xaxis: { title: { text: "Team", standoff: 12 }, tickangle: -30, automargin: true },
        yaxis: { title: { text: compYLabel, standoff: 8 } },
        showlegend: false,
        margin: { ...LAYOUT_BASE.margin, b: 80 },
      },
    };

    return { productivity, prodPie, npTrend, heatmap, absence, comparison };
  }, [filtered, prodChartType, heatmapMetric, compMetric, compAgg, t]);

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
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.productivity.data} layout={charts.productivity.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.prodPie.data} layout={charts.prodPie.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.npTrend.data} layout={charts.npTrend.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.heatmap.data} layout={charts.heatmap.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot data={charts.absence.data} layout={charts.absence.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot data={charts.comparison.data} layout={charts.comparison.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
      </Grid>

      <Accordion disableGutters elevation={0} sx={{ mt: 2, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography variant="subtitle2">📋 Teamdaten-Tabelle</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 0 }}>
          <TableContainer sx={{ maxHeight: 400 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {["Team", "Jahr", "Monat", "Teamgröße", "Leistung (%)", "Abwesenheit", "Gutschrift", "Echtzeit", "Status"].map((h) => (
                    <TableCell key={h} sx={{ fontWeight: 700, whiteSpace: "nowrap" }}>{h}</TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {filtered.slice(0, 500).map((r, i) => (
                  <TableRow key={i} hover>
                    <TableCell>{r.team_name}</TableCell>
                    <TableCell>{r.year}</TableCell>
                    <TableCell>{r.month}</TableCell>
                    <TableCell>{r.members_count}</TableCell>
                    <TableCell>{(r.performance * 100).toFixed(1)}</TableCell>
                    <TableCell>{r.abscence}</TableCell>
                    <TableCell>{r.sum_credit?.toFixed(0)}</TableCell>
                    <TableCell>{r.sum_used_realtime?.toFixed(0)}</TableCell>
                    <TableCell>{r.status}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
          <Typography variant="caption" sx={{ p: 1, display: "block", color: "text.secondary" }}>
            {filtered.length.toLocaleString()} Datensätze{filtered.length > 500 ? " (erste 500 angezeigt)" : ""}
          </Typography>
        </AccordionDetails>
      </Accordion>
    </Box>
  );
};

export default BICoworkersTab;
