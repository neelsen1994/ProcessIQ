import React, { useEffect, useState, useMemo } from "react";
import {
  Box,
  Card,
  CardContent,
  CircularProgress,
  Grid,
  Paper,
  Typography,
} from "@mui/material";
import { Plot } from "../plot";
import { useLanguage } from "../i18n/LanguageContext";
import { api, biServiceApi } from "../api";

const PLOT_CONFIG = { displaylogo: false, responsive: true };
const PLOT_LAYOUT_BASE = {
  autosize: true,
  margin: { l: 50, r: 20, t: 30, b: 80 },
  paper_bgcolor: "rgba(0,0,0,0)",
  plot_bgcolor: "rgba(0,0,0,0)",
  font: { size: 11 },
};

const fmtEur = (n) =>
  `€ ${n.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;

const BIOverviewTab = ({ perspectiveId, startDate, endDate, refreshKey }) => {
  const { t } = useLanguage();

  // ── PM chart data (unchanged) ────────────────────────────────────────────
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!perspectiveId) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .get("/pm-bi-overview/", {
        params: {
          perspective_id: perspectiveId,
          start_date: startDate || undefined,
          end_date: endDate || undefined,
        },
      })
      .then((resp) => {
        if (!cancelled) setData(resp.data);
      })
      .catch((err) => {
        if (cancelled) return;
        const detail =
          err?.response?.data?.detail || err?.message || "Unknown error";
        setError(detail);
        setData(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [perspectiveId, startDate, endDate, refreshKey]);

  // ── Business KPIs from BI_Service ────────────────────────────────────────
  const [bizData, setBizData] = useState(null);
  const [bizLoading, setBizLoading] = useState(false);

  useEffect(() => {
    setBizLoading(true);
    Promise.all([
      biServiceApi.get("/finance/invoices").catch(() => null),
      biServiceApi.get("/coworker/teams").catch(() => null),
    ])
      .then(([invResp, teamsResp]) => {
        const invoices = invResp?.data || [];
        const teams = teamsResp?.data || [];

        const openStatuses = ["OPEN", "DUE_SOON", "OVERDUE", "BLOCKED"];
        const openTotal = invoices
          .filter((i) => openStatuses.includes(i.status))
          .reduce((s, i) => s + (i.total_sum || 0), 0);

        const validInv = invoices.filter((i) => i.year && i.month);
        const maxYear = validInv.length
          ? Math.max(...validInv.map((i) => i.year))
          : 0;
        const latestYearInvs = validInv.filter((i) => i.year === maxYear);
        const maxMonth = latestYearInvs.length
          ? Math.max(...latestYearInvs.map((i) => i.month))
          : 0;
        const monthlyRevenue = validInv
          .filter((i) => i.year === maxYear && i.month === maxMonth)
          .reduce((s, i) => s + (i.total_sum || 0), 0);

        const overdue = invoices.filter((i) => i.status === "OVERDUE");
        const overdueCount = overdue.reduce((s, i) => s + (i.count || 0), 0);
        const avgDelay =
          overdue.length
            ? overdue.reduce((s, i) => s + (i.average_days_overdue || 0), 0) /
              overdue.length
            : 0;

        const teamData = teams.filter((tm) => tm.performance != null && tm.year);
        const latestTeamYear = teamData.length
          ? Math.max(...teamData.map((tm) => tm.year))
          : 0;
        const latestTeams = teamData.filter((tm) => tm.year === latestTeamYear);
        const teamPerf =
          latestTeams.length
            ? (latestTeams.reduce((s, tm) => s + (tm.performance || 0), 0) /
                latestTeams.length) *
              100
            : null;

        setBizData({ openTotal, monthlyRevenue, overdueCount, avgDelay, teamPerf });
      })
      .finally(() => setBizLoading(false));
  }, []);

  const bizKpis = useMemo(() => {
    if (!bizData) return [];
    const { openTotal, monthlyRevenue, overdueCount, avgDelay, teamPerf } = bizData;
    return [
      { key: "biOpenInvoices", value: fmtEur(openTotal) },
      { key: "biMonthlyRevenue", value: fmtEur(monthlyRevenue) },
      { key: "biOverdueBills", value: String(overdueCount) },
      {
        key: "biAvgPaymentDelay",
        value: avgDelay > 0 ? `${Math.round(avgDelay)} ${t("daysUnit")}` : "—",
      },
      {
        key: "biTeamPerformance",
        value: teamPerf != null ? `${teamPerf.toFixed(1)} %` : "—",
      },
    ];
  }, [bizData, t]);

  // ── PM chart payloads (unchanged) ────────────────────────────────────────
  const charts = useMemo(() => {
    if (!data) return null;

    const activityFreq = data.activity_frequency || [];
    const waitingTop = data.waiting_time_top || [];
    const throughput = data.throughput_monthly || [];
    const variantsTop = data.variants_top || [];
    const caseDur = data.case_duration_summary || [];
    const biTables = data.bi_tables || [];

    return {
      activityFreq: {
        data: [
          {
            type: "bar",
            x: activityFreq.map((r) => r.activity),
            y: activityFreq.map((r) => r.count),
            marker: { color: "#1976d2" },
          },
        ],
        layout: {
          ...PLOT_LAYOUT_BASE,
          title: { text: t("biActivityFrequency"), font: { size: 13 } },
          xaxis: { tickangle: -35, automargin: true },
          yaxis: { title: t("biEvents") },
        },
      },
      waiting: {
        data: [
          {
            type: "bar",
            x: waitingTop.map((r) => r.activity),
            y: waitingTop.map((r) => r.mean_days),
            marker: { color: "#ef6c00" },
            hovertemplate:
              "%{x}<br>" +
              t("biMeanWait") +
              ": %{y:.2f} d<extra></extra>",
          },
        ],
        layout: {
          ...PLOT_LAYOUT_BASE,
          title: { text: t("biWaitingTimeTop"), font: { size: 13 } },
          xaxis: { tickangle: -35, automargin: true },
          yaxis: { title: t("biMeanWait") + " (d)" },
        },
      },
      throughput: {
        data: [
          {
            type: "scatter",
            mode: "lines+markers",
            x: throughput.map((r) => r.month),
            y: throughput.map((r) => r.events),
            line: { color: "#2e7d32" },
          },
        ],
        layout: {
          ...PLOT_LAYOUT_BASE,
          title: { text: t("biThroughputMonthly"), font: { size: 13 } },
          xaxis: { type: "category", automargin: true },
          yaxis: { title: t("biEvents") },
        },
      },
      caseDur: {
        data: [
          {
            type: "bar",
            x: caseDur.map((r) => r.label),
            y: caseDur.map((r) => r.days),
            marker: { color: "#6a1b9a" },
          },
        ],
        layout: {
          ...PLOT_LAYOUT_BASE,
          title: { text: t("biCaseDurationSummary"), font: { size: 13 } },
          yaxis: { title: t("daysUnit") },
        },
      },
      variants: {
        data: [
          {
            type: "bar",
            x: variantsTop.map((r) => `#${r.rank}`),
            y: variantsTop.map((r) => r.cases),
            marker: { color: "#c62828" },
            hovertemplate:
              t("biVariant") +
              " %{x}<br>" +
              t("biCases") +
              ": %{y}<extra></extra>",
          },
        ],
        layout: {
          ...PLOT_LAYOUT_BASE,
          title: { text: t("biTopVariants"), font: { size: 13 } },
          xaxis: { title: t("biVariantRank") },
          yaxis: { title: t("biCases") },
        },
      },
      biTables: {
        data: [
          {
            type: "bar",
            orientation: "h",
            x: biTables.map((r) => r.row_count || 0),
            y: biTables.map((r) => r.table),
            marker: { color: "#00838f" },
          },
        ],
        layout: {
          ...PLOT_LAYOUT_BASE,
          title: { text: t("biTablesByRows"), font: { size: 13 } },
          xaxis: { title: t("biRowCount") },
          yaxis: { automargin: true },
          margin: { l: 180, r: 20, t: 30, b: 50 },
        },
      },
    };
  }, [data, t]);

  // ── Guards ───────────────────────────────────────────────────────────────
  if (!perspectiveId) {
    return (
      <Box
        sx={{
          flex: 1,
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          p: 2,
        }}
      >
        <Typography variant="body2" color="textSecondary">
          {t("biPickPerspective")}
        </Typography>
      </Box>
    );
  }

  if (loading) {
    return (
      <Box
        sx={{
          flex: 1,
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          p: 2,
        }}
      >
        <CircularProgress size={28} />
      </Box>
    );
  }

  if (error) {
    return (
      <Box
        sx={{
          flex: 1,
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          p: 2,
        }}
      >
        <Typography variant="body2" color="error" align="center">
          {error}
        </Typography>
      </Box>
    );
  }

  if (!data) {
    return (
      <Box
        sx={{
          flex: 1,
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          p: 2,
        }}
      >
        <Typography variant="body2" color="textSecondary">
          {t("noBiData")}
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ flex: 1, minHeight: 0, overflowY: "auto", p: 1 }}>

      {/* Business KPI row */}
      <Grid container spacing={1} sx={{ mb: 1 }}>
        {bizLoading ? (
          <Grid size={{ xs: 12 }}>
            <Box sx={{ display: "flex", justifyContent: "center", p: 1 }}>
              <CircularProgress size={20} />
            </Box>
          </Grid>
        ) : (
          bizKpis.map((k) => (
            <Grid key={k.key} size={{ xs: 6, sm: 4, md: 3 }}>
              <Card
                variant="outlined"
                sx={{ height: 70, borderColor: "primary.light" }}
              >
                <CardContent
                  sx={{
                    p: 1,
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    justifyContent: "center",
                    "&:last-child": { pb: 1 },
                  }}
                >
                  <Typography
                    variant="caption"
                    color="textSecondary"
                    align="center"
                  >
                    {t(k.key) || k.key}
                  </Typography>
                  <Typography variant="h6" align="center" fontWeight="bold">
                    {k.value}
                  </Typography>
                </CardContent>
              </Card>
            </Grid>
          ))
        )}
      </Grid>

      {/* PM charts */}
      <Grid container spacing={1}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
            <Plot
              data={charts.activityFreq.data}
              layout={charts.activityFreq.layout}
              config={PLOT_CONFIG}
              style={{ width: "100%", height: "100%" }}
              useResizeHandler
            />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
            <Plot
              data={charts.waiting.data}
              layout={charts.waiting.layout}
              config={PLOT_CONFIG}
              style={{ width: "100%", height: "100%" }}
              useResizeHandler
            />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot
              data={charts.throughput.data}
              layout={charts.throughput.layout}
              config={PLOT_CONFIG}
              style={{ width: "100%", height: "100%" }}
              useResizeHandler
            />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot
              data={charts.caseDur.data}
              layout={charts.caseDur.layout}
              config={PLOT_CONFIG}
              style={{ width: "100%", height: "100%" }}
              useResizeHandler
            />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot
              data={charts.variants.data}
              layout={charts.variants.layout}
              config={PLOT_CONFIG}
              style={{ width: "100%", height: "100%" }}
              useResizeHandler
            />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 280 }}>
            <Plot
              data={charts.biTables.data}
              layout={charts.biTables.layout}
              config={PLOT_CONFIG}
              style={{ width: "100%", height: "100%" }}
              useResizeHandler
            />
          </Paper>
        </Grid>
      </Grid>
    </Box>
  );
};

export default BIOverviewTab;
