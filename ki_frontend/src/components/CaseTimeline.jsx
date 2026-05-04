import React, { useMemo } from "react";
import { Box, Typography } from "@mui/material";
import { Plot } from "../plot";

const ROW_HEIGHT_PX = 44; // visual height reserved per timeline step
const CHROME_PX = 80;     // axis + margin overhead

const formatDuration = (ms) => {
  if (!ms || ms <= 0) return "—";
  const sec = Math.round(ms / 1000);
  if (sec < 60) return `${sec}s`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min} min`;
  const hr = Math.round((sec / 3600) * 10) / 10;
  if (hr < 48) return `${hr} h`;
  const days = Math.round((sec / 86400) * 10) / 10;
  return `${days} Tage`;
};

const CaseTimeline = ({ events }) => {
  const { traces, layout, plotHeight, totalLabel } = useMemo(() => {
    const safe = (Array.isArray(events) ? events : []).filter((e) => {
      // Skip events whose timestamps couldn't be parsed (defense in depth —
      // backend already drops NaT, but a "NaT" string would slip through here).
      const t = new Date(e?.timestamp).getTime();
      return Number.isFinite(t);
    });
    const tStart = safe.map((e) => new Date(e.timestamp).getTime());
    const tNext = safe.map((e, i) => {
      const n = new Date(e.next_timestamp || e.timestamp).getTime();
      return Number.isFinite(n) ? n : tStart[i];
    });
    // For single-event cases or zero-duration steps, give the bar a small
    // visible width so the user actually sees something on the timeline.
    const totalSpan = safe.length
      ? Math.max(tNext[tNext.length - 1] - tStart[0], 0)
      : 0;
    const minWidth = Math.max(totalSpan * 0.02, 60 * 1000); // ≥1 minute
    const widths = tStart.map((s, i) => Math.max(tNext[i] - s, minWidth));
    const labels = safe.map((e, i) => `${i + 1}. ${e.activity}`);
    const realDurations = tStart.map((s, i) => Math.max(tNext[i] - s, 0));
    const durations = realDurations.map(formatDuration);

    const totalMs = safe.length ? tNext[tNext.length - 1] - tStart[0] : 0;

    const bars = {
      type: "bar",
      orientation: "h",
      base: tStart,
      x: widths,
      y: labels,
      marker: { color: "#1976d2", line: { color: "#0d47a1", width: 1 } },
      text: durations,
      textposition: "outside",
      cliponaxis: false,
      hovertemplate:
        "<b>%{y}</b><br>Start: %{base|%d.%m.%Y %H:%M}<br>Dauer: %{text}<extra></extra>",
    };

    const markers = {
      type: "scatter",
      mode: "markers",
      x: tStart,
      y: labels,
      marker: { size: 10, color: "#0d47a1", symbol: "circle" },
      hovertemplate: "%{y}<br>%{x|%d.%m.%Y %H:%M}<extra></extra>",
      showlegend: false,
    };

    const layout = {
      margin: { l: 240, r: 30, t: 12, b: 36 },
      xaxis: {
        type: "date",
        showgrid: true,
        gridcolor: "#eceff1",
      },
      yaxis: {
        autorange: "reversed",
        automargin: true,
        showgrid: false,
      },
      showlegend: false,
      bargap: 0.45,
      plot_bgcolor: "white",
      paper_bgcolor: "white",
    };

    const plotHeight = Math.max(safe.length, 1) * ROW_HEIGHT_PX + CHROME_PX;
    const totalLabel = safe.length > 1 ? `${safe.length} Schritte · Gesamtdauer ${formatDuration(totalMs)}` : null;

    return { traces: [bars, markers], layout, plotHeight, totalLabel };
  }, [events]);

  if (!events || events.length === 0 || traces[0].x.length === 0) {
    return (
      <Box sx={{ display: "flex", justifyContent: "center", alignItems: "center", flex: 1, p: 2 }}>
        <Typography variant="body2" color="textSecondary" align="center">
          Für diesen Fall liegen keine Ereignisse mit gültigen Zeitstempeln vor.
          <br />
          (Quelldaten enthalten möglicherweise leere oder ungültige Datumsfelder.)
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", minHeight: 0, overflowY: "auto" }}>
      {totalLabel && (
        <Typography variant="caption" sx={{ color: "text.secondary", px: 1, pb: 0.5 }}>
          {totalLabel}
        </Typography>
      )}
      <Box sx={{ width: "100%", height: `${plotHeight}px`, flex: "0 0 auto" }}>
        <Plot
          data={traces}
          layout={layout}
          config={{ displaylogo: false, responsive: true }}
          style={{ width: "100%", height: "100%" }}
          useResizeHandler
        />
      </Box>
    </Box>
  );
};

export default CaseTimeline;
