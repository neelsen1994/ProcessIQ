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
import { api } from "../api";

const PLOT_CONFIG = { displaylogo: false, responsive: true };
const PLOT_LAYOUT_BASE = {
  autosize: true,
  margin: { l: 50, r: 20, t: 30, b: 80 },
  paper_bgcolor: "rgba(0,0,0,0)",
  plot_bgcolor: "rgba(0,0,0,0)",
  font: { size: 11 },
};

const formatNumber = (v) => {
  if (v === null || v === undefined) return "—";
  if (typeof v !== "number") return String(v);
  if (Math.abs(v) >= 1000) return v.toLocaleString();
  if (Number.isInteger(v)) return String(v);
  return v.toFixed(2);
};

const BIOverviewTab = ({ perspectiveId, startDate, endDate, refreshKey }) => {
  const { t } = useLanguage();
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

  if (!perspectiveId) {
    return (
      <Box sx={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center", p: 2 }}>
        <Typography variant="body2" color="textSecondary">
          {t("biPickPerspective")}
        </Typography>
      </Box>
    );
  }

  if (loading) {
    return (
      <Box sx={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center", p: 2 }}>
        <CircularProgress size={28} />
      </Box>
    );
  }

  if (error) {
    return (
      <Box sx={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center", p: 2 }}>
        <Typography variant="body2" color="error" align="center">
          {error}
        </Typography>
      </Box>
    );
  }

  if (!data) {
    return (
      <Box sx={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center", p: 2 }}>
        <Typography variant="body2" color="textSecondary">
          {t("noBiData")}
        </Typography>
      </Box>
    );
  }

  const kpis = data.kpis || [];

  return (
    <Box sx={{ flex: 1, minHeight: 0, overflowY: "auto", p: 1 }}>
      <Grid container spacing={1} sx={{ mb: 1 }}>
        {kpis.map((k) => (
          <Grid key={k.key} size={{ xs: 6, sm: 4, md: 3 }}>
            <Card variant="outlined" sx={{ height: 70 }}>
              <CardContent sx={{ p: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", "&:last-child": { pb: 1 } }}>
                <Typography variant="caption" color="textSecondary" align="center">
                  {t(k.key) || k.key}
                </Typography>
                <Typography variant="h6" align="center">
                  {formatNumber(k.value)}
                </Typography>
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>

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
