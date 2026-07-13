import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Divider, Grid,
  Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../../plot";
import { biClientBApi } from "../../../api";
import {
  PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX,
} from "../biUtils";

const CACHE = {
  planning: "gott:coworkers/planning/v1",
  time:     "gott:coworkers/time/v1",
};
const cacheGet = (k) => { try { return JSON.parse(sessionStorage.getItem(k) || "null"); } catch { return null; } };
const cacheSet = (k, v) => { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch {} };

const BICBCoworkersTab = ({ filters, onOptionsReady }) => {
  const [planning, setPlanning] = useState([]);
  const [timeAgg,  setTimeAgg]  = useState([]);
  const [load,     setLoad]     = useState({ planning: true, time: true });
  const [error,    setError]    = useState("");

  useEffect(() => {
    const cachedPlan = cacheGet(CACHE.planning);
    const cachedTime = cacheGet(CACHE.time);
    if (cachedPlan) { setPlanning(cachedPlan); setLoad((s) => ({ ...s, planning: false })); }
    if (cachedTime) { setTimeAgg(cachedTime);  setLoad((s) => ({ ...s, time:     false })); }

    const pushOpts = (plan, time) => {
      const years = [
        ...(plan || []).map((p) => p.year),
        ...(time || []).filter((t) => t.year && t.year >= 2000).map((t) => t.year),
      ].filter((y) => y != null);
      // Cost-center labels: name when present, else "CC #<id>"
      const seen = new Set();
      const ccs = [];
      (time || []).forEach((t) => {
        if (t.cost_center_id == null) return;
        const label = (t.cost_center_name && String(t.cost_center_name).trim())
          ? String(t.cost_center_name).trim()
          : `CC #${t.cost_center_id}`;
        if (!seen.has(label)) { seen.add(label); ccs.push(label); }
      });
      const opts = {};
      if (ccs.length) opts.costCenters = ccs.sort();
      if (years.length) {
        opts.yearMin = Math.min(...years);
        opts.yearMax = Math.max(...years);
      }
      if (Object.keys(opts).length) onOptionsReady(opts);
    };

    pushOpts(cachedPlan, cachedTime);

    if (!cachedPlan) {
      biClientBApi.get("/coworkers/planning")
        .then((r) => {
          const data = r.data || [];
          setPlanning(data);
          cacheSet(CACHE.planning, data);
          pushOpts(data, cachedTime);
        })
        .catch(() => setError((p) => p || "Planning fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, planning: false })));
    }
    if (!cachedTime) {
      biClientBApi.get("/coworkers/time")
        .then((r) => {
          const data = r.data || [];
          setTimeAgg(data);
          cacheSet(CACHE.time, data);
          pushOpts(cachedPlan, data);
        })
        .catch(() => setError((p) => p || "Time records fetch failed."))
        .finally(() => setLoad((s) => ({ ...s, time: false })));
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, costCenters: fCC } = filters;

  // Build the same cost-center label used for filter options
  const ccLabel = (r) => {
    if (r.cost_center_id == null) return null;
    return (r.cost_center_name && String(r.cost_center_name).trim())
      ? String(r.cost_center_name).trim()
      : `CC #${r.cost_center_id}`;
  };

  const fPlan = useMemo(() => planning.filter((p) =>
    p.year != null && p.year >= yearRange[0] && p.year <= yearRange[1]
  ), [planning, yearRange]);

  const fTime = useMemo(() => timeAgg.filter((t) => {
    if (t.year == null || t.year < yearRange[0] || t.year > yearRange[1]) return false;
    if (fCC && fCC.length > 0) {
      const lbl = ccLabel(t);
      if (!lbl || !fCC.includes(lbl)) return false;
    }
    return true;
  }), [timeAgg, yearRange, fCC]);

  // â”€â”€ KPIs â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const kpis = useMemo(() => {
    const maxTeam = fPlan.reduce((m, p) => Math.max(m, p.team_size || 0), 0);
    const totalPlanned = fPlan.reduce((s, p) => s + (p.planned_hours || 0), 0);
    const totalLabour  = fTime.reduce((s, t) => s + (t.total_labour_cost || 0), 0);
    // Avg employees per month: sum(employee_count) / distinct (year-month)
    const months = new Set(fTime.map((t) => `${t.year}-${t.month}`));
    const sumEmp = fTime.reduce((s, t) => s + (t.employee_count || 0), 0);
    const avgEmp = months.size > 0 ? sumEmp / months.size : 0;
    return [
      { label: "Max Team Size (week)",  value: load.planning && fPlan.length === 0 ? "â€¦" : String(maxTeam) },
      { label: "Total Planned Hours",   value: load.planning && fPlan.length === 0 ? "â€¦" : `${Math.round(totalPlanned).toLocaleString()} h` },
      { label: "Total Labour Cost",     value: load.time     && fTime.length === 0 ? "â€¦" : fmtEur(totalLabour) },
      { label: "Avg Employees / Month", value: load.time     && fTime.length === 0 ? "â€¦" : avgEmp.toFixed(1) },
    ];
  }, [fPlan, fTime, load]);

  // â”€â”€ Charts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
  const charts = useMemo(() => {
    // Planning sorted (year, week)
    const planSorted = [...fPlan].sort((a, b) =>
      (a.year - b.year) || (a.week - b.week)
    );
    const planLabels = planSorted.map((p) => `${p.year} W${String(p.week).padStart(2, "0")}`);

    // 1. Team size per week
    const teamSize = {
      data: planSorted.length > 0
        ? [{
            type: "scatter", mode: "lines+markers",
            x: planLabels, y: planSorted.map((p) => p.team_size || 0),
            line: { color: "#1565c0" },
          }]
        : [{ type: "scatter", x: [], y: [] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Team Size per Planning Week", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "TeamgrÃ¶ÃŸe", standoff: 8 } },
      },
    };

    // 2. Planned vs contingent + utilization overlay
    const plannedHrs   = planSorted.map((p) => p.planned_hours   || 0);
    const contingentHr = planSorted.map((p) => p.contingent_hours || 0);
    const utilization  = planSorted.map((p) => {
      if (!p.contingent_hours) return 0;
      return Math.min(200, Math.max(0, (p.planned_hours / p.contingent_hours) * 100));
    });
    const utilization2 = {
      data: planSorted.length > 0
        ? [
            { type: "scatter", mode: "lines", name: "Contingent (Capacity)",
              x: planLabels, y: contingentHr,
              line: { color: "#aaaaaa", dash: "dot" } },
            { type: "scatter", mode: "lines", name: "Planned Hours",
              x: planLabels, y: plannedHrs, fill: "tozeroy",
              line: { color: "#1565c0" }, fillcolor: "rgba(21,101,192,0.15)" },
            { type: "scatter", mode: "lines", name: "Utilization %",
              x: planLabels, y: utilization, yaxis: "y2",
              line: { color: "orange", width: 2 } },
          ]
        : [{ type: "scatter", x: [], y: [] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Planned vs Capacity (with Utilization %)", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis:  { title: { text: "Stunden", standoff: 8 } },
        yaxis2: { title: { text: "Auslastung (%)", standoff: 8 }, overlaying: "y", side: "right", range: [0, 150] },
        legend: { orientation: "h", y: -0.25 },
      },
    };

    // 3. Monthly labour cost from /coworkers/time
    const periodOf = (t) => `${t.year}-${String(t.month).padStart(2, "0")}`;
    const periods = [...new Set(fTime.map(periodOf))].sort();
    const labCost = periods.map((p) =>
      fTime.filter((t) => periodOf(t) === p).reduce((s, t) => s + (t.total_labour_cost || 0), 0)
    );
    const empMonth = periods.map((p) =>
      fTime.filter((t) => periodOf(t) === p).reduce((s, t) => s + (t.employee_count || 0), 0)
    );
    const labourMonthly = {
      data: periods.length > 0
        ? [{ type: "bar", x: periods, y: labCost, marker: { color: "#1565c0" } }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Monthly Labour Cost (Time Records)", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "â‚¬", standoff: 8 } },
      },
    };
    const empMonthly = {
      data: periods.length > 0
        ? [{ type: "scatter", mode: "lines+markers", x: periods, y: empMonth, line: { color: "#388e3c" } }]
        : [{ type: "scatter", x: [], y: [] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Monthly Employee Time Record Entries", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        yaxis: { title: { text: "EintrÃ¤ge", standoff: 8 } },
      },
    };

    // 4. Top 15 cost centers by labour cost
    const ccMap = {};
    fTime.forEach((t) => {
      const k = ccLabel(t);
      if (!k) return;
      ccMap[k] = (ccMap[k] || 0) + (t.total_labour_cost || 0);
    });
    const ccSorted = Object.entries(ccMap).sort((a, b) => b[1] - a[1]).slice(0, 15);
    const topCC = {
      data: ccSorted.length > 0
        ? [{
            type: "bar", orientation: "h",
            x: ccSorted.map(([, v]) => v).reverse(),
            y: ccSorted.map(([k]) => k).reverse(),
            marker: { color: "#1976d2" },
          }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Top 15 Cost Centers by Labour Cost", font: { size: 13 } },
        margin: { l: 110, r: 30, t: 40, b: 40 },
        xaxis: { title: { text: "Lohnkosten (â‚¬)" } },
      },
    };

    // 5. Heatmap: month Ã— top-20 cost centers (z = labour cost)
    const ccTotals = Object.entries(ccMap).sort((a, b) => b[1] - a[1]).slice(0, 20).map(([k]) => k);
    const hmPeriods = periods;
    const z = ccTotals.map((cc) =>
      hmPeriods.map((p) =>
        fTime.filter((t) => ccLabel(t) === cc && periodOf(t) === p)
             .reduce((s, t) => s + (t.total_labour_cost || 0), 0)
      )
    );
    const heatmap = {
      data: ccTotals.length > 0 && hmPeriods.length > 0
        ? [{ type: "heatmap", x: hmPeriods, y: ccTotals, z, colorscale: "Viridis",
             colorbar: { title: { text: "â‚¬" } } }]
        : [{ type: "bar", x: ["â€”"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: "Labour Cost Heatmap (top 20 cost centers)", font: { size: 13 } },
        xaxis: { title: { text: "Monat", standoff: 12 }, tickangle: -45, automargin: true },
        margin: { l: 110, r: 30, t: 40, b: 60 },
      },
    };

    return { teamSize, utilization2, labourMonthly, empMonthly, topCC, heatmap };
  }, [fPlan, fTime]); // eslint-disable-line react-hooks/exhaustive-deps

  const allEmpty = planning.length === 0 && timeAgg.length === 0;
  const allLoading = load.planning && load.time;
  if (allEmpty && allLoading) return (
    <Box sx={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", p: 4, gap: 1 }}>
      <CircularProgress />
      <Typography variant="caption" color="textSecondary">Fetching coworker dataâ€¦</Typography>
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
      <Alert severity="info" sx={{ mb: 1 }}>
        â„¹ï¸ <strong>Data note:</strong> Explicit team records (<code>STAFFPLANNINGTEAM</code>) aren't populated in this database. Workforce data is shown from weekly staff planning and monthly time records â€” reliable proxies for team size and labour cost.
      </Alert>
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

      {/* â”€â”€â”€ Section 1: Staff Planning â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mt: 1, mb: 1, fontWeight: 600 }}>ðŸ“… Staff Planning</Typography>
      {load.planning && planning.length === 0
        ? <InlineLoader label="Loading staff planningâ€¦" />
        : (
          <Grid container spacing={1}>
            <Grid size={{ xs: 12 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
                <Plot data={charts.teamSize.data} layout={charts.teamSize.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Paper>
            </Grid>
            <Grid size={{ xs: 12 }}>
              <Paper variant="outlined" sx={{ p: 1, height: 360 }}>
                <Plot data={charts.utilization2.data} layout={charts.utilization2.layout}
                  config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
              </Paper>
            </Grid>
          </Grid>
        )}

      <Divider sx={{ my: 3 }} />

      {/* â”€â”€â”€ Section 2: Time records / Labour cost â”€â”€â”€ */}
      <Typography variant="h6" sx={{ mb: 1, fontWeight: 600 }}>â±ï¸ Time Records & Labour Cost</Typography>
      {load.time && timeAgg.length === 0
        ? <InlineLoader label="Loading time recordsâ€¦" />
        : (
          <>
            <Grid container spacing={1}>
              <Grid size={{ xs: 12, md: 6 }}>
                <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
                  <Plot data={charts.labourMonthly.data} layout={charts.labourMonthly.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Paper>
              </Grid>
              <Grid size={{ xs: 12, md: 6 }}>
                <Paper variant="outlined" sx={{ p: 1, height: 320 }}>
                  <Plot data={charts.empMonthly.data} layout={charts.empMonthly.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Paper>
              </Grid>
              <Grid size={{ xs: 12 }}>
                <Paper variant="outlined" sx={{ p: 1, height: 380 }}>
                  <Plot data={charts.topCC.data} layout={charts.topCC.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Paper>
              </Grid>
              <Grid size={{ xs: 12 }}>
                <Paper variant="outlined" sx={{ p: 1, height: 440 }}>
                  <Plot data={charts.heatmap.data} layout={charts.heatmap.layout}
                    config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
                </Paper>
              </Grid>
            </Grid>
          </>
        )}

      <Divider sx={{ my: 3 }} />

      {/* â”€â”€â”€ Staff Planning table â”€â”€â”€ */}
      <Accordion disableGutters elevation={0} sx={{ "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
          <Typography variant="subtitle2">Staff Planning Records ({fPlan.length})</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 1 }}>
          <TableContainer sx={{ maxHeight: 360 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {["Name", "Year", "Week", "Month", "Team Size", "Planned Hours", "Contingent Hours"].map((h) => (
                    <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>{h}</TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {[...fPlan]
                  .sort((a, b) => (b.year - a.year) || (b.week - a.week))
                  .slice(0, 500)
                  .map((r, idx) => (
                    <TableRow key={idx} hover>
                      <TableCell sx={{ fontSize: "0.72rem" }}>{r.name || "â€”"}</TableCell>
                      <TableCell sx={{ fontSize: "0.72rem" }}>{r.year}</TableCell>
                      <TableCell sx={{ fontSize: "0.72rem" }}>{r.week}</TableCell>
                      <TableCell sx={{ fontSize: "0.72rem" }}>{r.month}</TableCell>
                      <TableCell sx={{ fontSize: "0.72rem" }}>{r.team_size}</TableCell>
                      <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{(r.planned_hours || 0).toLocaleString(undefined, { maximumFractionDigits: 1 })}</TableCell>
                      <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{(r.contingent_hours || 0).toLocaleString(undefined, { maximumFractionDigits: 1 })}</TableCell>
                    </TableRow>
                  ))}
              </TableBody>
            </Table>
          </TableContainer>
          {fPlan.length > 500 && (
            <Typography variant="caption" color="textSecondary" sx={{ mt: 0.5, display: "block" }}>
              Showing first 500 of {fPlan.length} planning rows.
            </Typography>
          )}
        </AccordionDetails>
      </Accordion>
    </Box>
  );
};

export default BICBCoworkersTab;
