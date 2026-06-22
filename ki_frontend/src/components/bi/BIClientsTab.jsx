import React, { useEffect, useState, useMemo } from "react";
import {
  Accordion, AccordionDetails, AccordionSummary,
  Alert, Box, Card, CardContent, CircularProgress, Grid, MenuItem,
  Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { Plot } from "../../plot";
import { biServiceApi } from "../../api";
import { useLanguage } from "../../i18n/LanguageContext";
import {
  PLOT_CONFIG, LAYOUT_BASE, fmtEur, KPI_CARD_SX, KPI_CONTENT_SX,
  SIZE_ORDER, SIZE_LABEL, SIZE_COLORS, toIso3, CUR_YEAR,
} from "./biUtils";

const BIClientsTab = ({ filters, onOptionsReady }) => {
  const { t } = useLanguage();
  const [clients, setClients] = useState([]);
  const [loading, setLoading]  = useState(true);
  const [error, setError]      = useState("");
  const [treemapMode,  setTreemapMode]  = useState("size"); // "size" | "sizeid"
  const [tableSortCol, setTableSortCol] = useState("total");
  const [tableSortAsc, setTableSortAsc] = useState(false);
  const [tableSearch,  setTableSearch]  = useState("");

  useEffect(() => {
    setLoading(true);
    biServiceApi
      .get("/clients/?fetchProjects=true")
      .then((res) => {
        const raw = res.data || [];
        const enriched = raw.map((c) => {
          const projs = (c.projects || []).map((p) => ({
            ...p,
            _year: parseInt(String(p.startDate || "").slice(0, 4)) || null,
          }));
          const total = projs.reduce((s, p) => s + (p.total_cost || 0), 0);
          return {
            ...c,
            _projects: projs,
            _total: total,
            _numProj: projs.length,
            _avg: projs.length > 0 ? total / projs.length : 0,
            _recurring: projs.length > 1,
          };
        });
        setClients(enriched);

        const countries = [...new Set(enriched.map((c) => c.country).filter(Boolean))].sort();
        const allYears = enriched.flatMap((c) => c._projects.map((p) => p._year).filter(Boolean));
        onOptionsReady({
          countries,
          yearMin: allYears.length ? Math.min(...allYears) : 2010,
          yearMax: allYears.length ? Math.max(...allYears) : CUR_YEAR,
        });
      })
      .catch(() => setError("BI-Service nicht erreichbar."))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const { yearRange, countries: fCountries, custType, sizes, minProjects, minValue } = filters;

  const filtered = useMemo(() => {
    return clients
      .filter((c) => {
        if (fCountries.length > 0 && !fCountries.includes(c.country)) return false;
        if (custType === "recurring" && !c._recurring) return false;
        if (custType === "new" && c._recurring) return false;
        const filteredProjs = c._projects.filter(
          (p) =>
            sizes.includes(p.project_size) &&
            (p._year == null || (p._year >= yearRange[0] && p._year <= yearRange[1]))
        );
        if (filteredProjs.length < minProjects) return false;
        const filteredTotal = filteredProjs.reduce((s, p) => s + (p.total_cost || 0), 0);
        if (filteredTotal < minValue) return false;
        const filteredAvg = filteredProjs.length > 0 ? filteredTotal / filteredProjs.length : 0;
        return { ...c, _fProjs: filteredProjs, _fTotal: filteredTotal, _fAvg: filteredAvg };
      })
      .map((c) => {
        const fp = c._projects.filter(
          (p) =>
            sizes.includes(p.project_size) &&
            (p._year == null || (p._year >= yearRange[0] && p._year <= yearRange[1]))
        );
        const ft = fp.reduce((s, p) => s + (p.total_cost || 0), 0);
        return { ...c, _fProjs: fp, _fTotal: ft, _fAvg: fp.length > 0 ? ft / fp.length : 0 };
      });
  }, [clients, fCountries, custType, sizes, yearRange, minProjects, minValue]);

  const allProjects = useMemo(
    () => filtered.flatMap((c) => c._fProjs),
    [filtered]
  );
  const recurringClients = useMemo(() => filtered.filter((c) => c._recurring), [filtered]);

  const kpis = useMemo(() => {
    if (filtered.length === 0) {
      return [
        { label: t("biRecurringClients"), value: "—" },
        { label: t("biAvgProjectValue"),  value: "—" },
        { label: t("biBigProjects"),       value: "—" },
        { label: t("biTopRegion"),         value: "—" },
      ];
    }
    const recurringPct = ((recurringClients.length / filtered.length) * 100).toFixed(1);
    const avgVal = allProjects.length
      ? allProjects.reduce((s, p) => s + (p.total_cost || 0), 0) / allProjects.length
      : 0;
    const bigPct = allProjects.length
      ? (
          (allProjects.filter((p) => ["BIG", "VERY_BIG"].includes(p.project_size)).length /
            allProjects.length) *
          100
        ).toFixed(1)
      : 0;
    const ctryCounts = filtered.reduce((acc, c) => {
      if (c.country) acc[c.country] = (acc[c.country] || 0) + 1;
      return acc;
    }, {});
    const topRegion = Object.keys(ctryCounts).length
      ? Object.keys(ctryCounts).reduce((a, b) => (ctryCounts[a] > ctryCounts[b] ? a : b))
      : "—";
    const topPct = topRegion !== "—"
      ? ((ctryCounts[topRegion] / filtered.length) * 100).toFixed(1)
      : null;

    return [
      { label: t("biRecurringClients"), value: `${recurringPct}%` },
      { label: t("biAvgProjectValue"),  value: fmtEur(avgVal) },
      { label: t("biBigProjects"),       value: `${bigPct}%` },
      { label: t("biTopRegion"),         value: topRegion !== "—" ? `${topRegion} (${topPct}%)` : "—" },
    ];
  }, [filtered, recurringClients, allProjects, t]);

  const charts = useMemo(() => {
    const newClients = filtered.filter((c) => !c._recurring);

    // 1. New vs Recurring by project size (grouped bar)
    const barRows = SIZE_ORDER.filter((sz) => sizes.includes(sz)).map((sz) => {
      const label = SIZE_LABEL[sz];
      const total = allProjects.filter((p) => p.project_size === sz).length;
      if (!total) return null;
      const rec = recurringClients.flatMap((c) => c._fProjs).filter((p) => p.project_size === sz).length;
      const nw  = newClients.flatMap((c) => c._fProjs).filter((p) => p.project_size === sz).length;
      return { label, rec: total > 0 ? +((rec / total) * 100).toFixed(1) : 0, nw: total > 0 ? +((nw / total) * 100).toFixed(1) : 0 };
    }).filter(Boolean);

    const newVsRecurring = {
      data: barRows.length > 0
        ? [
            { type: "bar", name: t("biCustRecurring"), x: barRows.map((r) => r.label), y: barRows.map((r) => r.rec), marker: { color: "#1976d2" } },
            { type: "bar", name: t("biCustNew"),        x: barRows.map((r) => r.label), y: barRows.map((r) => r.nw),  marker: { color: "#ff9800" } },
          ]
        : [{ type: "bar", x: ["—"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cliNewVsRecurring"), font: { size: 13 } },
        barmode: "group",
        xaxis: { title: { text: "Projektgröße" } },
        yaxis: { title: { text: "%", standoff: 8 } },
        legend: { orientation: "h", y: -0.2 },
      },
    };

    // 2. Choropleth (europe)
    const countryMap = {};
    filtered.forEach((c) => {
      const iso3 = toIso3(c.country);
      if (!iso3) return;
      if (!countryMap[iso3]) countryMap[iso3] = { iso3, count: 0, value: 0 };
      countryMap[iso3].count += 1;
      countryMap[iso3].value += c._fTotal;
    });
    const mapRows = Object.values(countryMap);
    const choropleth = {
      data: mapRows.length > 0
        ? [{
            type: "choropleth",
            locationmode: "ISO-3",
            locations: mapRows.map((r) => r.iso3),
            z: mapRows.map((r) => r.count),
            text: mapRows.map((r) => r.iso3),
            colorscale: "Plasma",
            colorbar: { title: { text: "Kunden" } },
          }]
        : [{ type: "bar", x: ["—"], y: [0] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cliGeoDistribution"), font: { size: 13 } },
        geo: { scope: "europe", showcoastlines: true, coastlinecolor: "Gray" },
        margin: { t: 40, l: 0, r: 0, b: 0 },
      },
    };

    // 3. Avg project value over time (scatter line)
    const yearValueMap = {};
    allProjects.forEach((p) => {
      if (!p._year) return;
      if (!yearValueMap[p._year]) yearValueMap[p._year] = { sum: 0, cnt: 0 };
      yearValueMap[p._year].sum += p.total_cost || 0;
      yearValueMap[p._year].cnt += 1;
    });
    const sortedYears = Object.keys(yearValueMap).map(Number).sort();
    const avgOverTime = {
      data: sortedYears.length > 0
        ? [{
            type: "scatter",
            mode: "lines+markers",
            x: sortedYears,
            y: sortedYears.map((yr) => +(yearValueMap[yr].sum / yearValueMap[yr].cnt).toFixed(0)),
            line: { color: "#1976d2" },
          }]
        : [{ type: "scatter", x: [], y: [] }],
      layout: {
        ...LAYOUT_BASE,
        title: { text: t("cliProjectValueTime"), font: { size: 13 } },
        xaxis: { title: { text: "Jahr" } },
        yaxis: { title: { text: "€", standoff: 8 } },
      },
    };

    // 4. Project size treemap — "size only" or hierarchical "size + project ID"
    let sizeTreemapData;
    if (treemapMode === "sizeid") {
      const groups = {};
      allProjects.forEach((p) => {
        const sz = SIZE_LABEL[p.project_size] || p.project_size || "?";
        if (!groups[sz]) groups[sz] = [];
        groups[sz].push(p);
      });
      const tmLabels = [], tmParents = [], tmValues = [], tmColors = [];
      Object.entries(groups).forEach(([szLabel, projs]) => {
        const szColor = SIZE_COLORS[szLabel] || "#888";
        tmLabels.push(szLabel);
        tmParents.push("");
        tmValues.push(projs.reduce((s, p) => s + Math.max(p.total_cost || 0, 1), 0));
        tmColors.push(szColor);
        projs.forEach((p) => {
          tmLabels.push(String(p.project_id || "—"));
          tmParents.push(szLabel);
          tmValues.push(Math.max(p.total_cost || 0, 1));
          tmColors.push(szColor);
        });
      });
      sizeTreemapData = tmLabels.length > 0
        ? [{ type: "treemap", labels: tmLabels, parents: tmParents, values: tmValues,
             marker: { colors: tmColors }, branchvalues: "total", textinfo: "label+value" }]
        : [{ type: "bar", x: ["—"], y: [0] }];
    } else {
      const sizeMap = {};
      allProjects.forEach((p) => {
        const lbl = SIZE_LABEL[p.project_size] || p.project_size || "Unknown";
        sizeMap[lbl] = (sizeMap[lbl] || 0) + Math.max(p.total_cost || 0, 1);
      });
      const sizeKeys = Object.keys(sizeMap);
      sizeTreemapData = sizeKeys.length > 0
        ? [{ type: "treemap", labels: sizeKeys, parents: sizeKeys.map(() => ""),
             values: sizeKeys.map((k) => sizeMap[k]),
             marker: { colors: sizeKeys.map((k) => SIZE_COLORS[k] || "#888") },
             textinfo: "label+percent root" }]
        : [{ type: "bar", x: ["—"], y: [0] }];
    }
    const sizeTreemap = {
      data: sizeTreemapData,
      layout: {
        ...LAYOUT_BASE,
        title: {
          text: treemapMode === "sizeid" ? "Project Sizes — All Projects" : t("cliProjectSizes"),
          font: { size: 13 },
        },
        margin: { t: 40, l: 0, r: 0, b: 0 },
      },
    };

    return { newVsRecurring, choropleth, avgOverTime, sizeTreemap };
  }, [filtered, recurringClients, allProjects, sizes, treemapMode, t]);

  const sortedClients = useMemo(() => {
    const rows = filtered.filter((c) =>
      !tableSearch || (c.name || "").toLowerCase().includes(tableSearch.toLowerCase())
    );
    return [...rows].sort((a, b) => {
      let va, vb;
      if      (tableSortCol === "total") { va = a._fTotal;            vb = b._fTotal; }
      else if (tableSortCol === "avg")   { va = a._fAvg;              vb = b._fAvg; }
      else if (tableSortCol === "num")   { va = a._fProjs?.length||0; vb = b._fProjs?.length||0; }
      else                               { va = a.name || "";         vb = b.name || ""; }
      if (typeof va === "number" && typeof vb === "number") return tableSortAsc ? va - vb : vb - va;
      return tableSortAsc ? String(va).localeCompare(String(vb)) : String(vb).localeCompare(String(va));
    });
  }, [filtered, tableSortCol, tableSortAsc, tableSearch]);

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
            <Plot data={charts.newVsRecurring.data} layout={charts.newVsRecurring.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.choropleth.data} layout={charts.choropleth.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Paper variant="outlined" sx={{ p: 1, height: 300 }}>
            <Plot data={charts.avgOverTime.data} layout={charts.avgOverTime.layout}
              config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
          </Paper>
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
            <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
              <ToggleButtonGroup
                size="small" exclusive value={treemapMode}
                onChange={(_, v) => v && setTreemapMode(v)}
              >
                <ToggleButton value="size"   sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Size only</ToggleButton>
                <ToggleButton value="sizeid" sx={{ px: 1, py: 0.25, fontSize: "0.7rem", textTransform: "none" }}>Size + ID</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Paper variant="outlined" sx={{ p: 1, height: 278 }}>
              <Plot data={charts.sizeTreemap.data} layout={charts.sizeTreemap.layout}
                config={PLOT_CONFIG} style={{ width: "100%", height: "100%" }} useResizeHandler />
            </Paper>
          </Box>
        </Grid>
      </Grid>

      {/* Client Overview table */}
      <Accordion disableGutters elevation={0} sx={{ mt: 2, "&:before": { display: "none" }, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ minHeight: 40, "& .MuiAccordionSummary-content": { my: 0.5 } }}>
          <Typography variant="subtitle2">Client Overview ({filtered.length} clients)</Typography>
        </AccordionSummary>
        <AccordionDetails sx={{ p: 1 }}>
          <Box sx={{ display: "flex", gap: 1, mb: 1, alignItems: "center", flexWrap: "wrap" }}>
            <TextField
              size="small" placeholder="Search client…" value={tableSearch}
              onChange={(e) => setTableSearch(e.target.value)}
              sx={{ width: 160 }}
            />
            <TextField
              select size="small" label="Sort by" value={tableSortCol}
              onChange={(e) => setTableSortCol(e.target.value)}
              sx={{ width: 160 }}
            >
              <MenuItem value="total">Total Value (€)</MenuItem>
              <MenuItem value="avg">Avg Value (€)</MenuItem>
              <MenuItem value="num"># Projects</MenuItem>
              <MenuItem value="name">Client</MenuItem>
            </TextField>
            <ToggleButtonGroup
              size="small" exclusive
              value={tableSortAsc ? "asc" : "desc"}
              onChange={(_, v) => v && setTableSortAsc(v === "asc")}
            >
              <ToggleButton value="asc"  sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Asc</ToggleButton>
              <ToggleButton value="desc" sx={{ px: 1.5, py: 0.25, textTransform: "none" }}>Desc</ToggleButton>
            </ToggleButtonGroup>
          </Box>
          <TableContainer sx={{ maxHeight: 340 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {["Client","Total (€)","Avg (€)","# Projects","Recurring","ZIP","City","Country"].map((h) => (
                    <TableCell key={h} sx={{ fontWeight: 600, fontSize: "0.72rem", whiteSpace: "nowrap", backgroundColor: "grey.50" }}>
                      {h}
                    </TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {sortedClients.map((c, idx) => (
                  <TableRow key={idx} hover>
                    <TableCell sx={{ fontSize: "0.72rem" }}>{c.name || "—"}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(c._fTotal)}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem", whiteSpace: "nowrap" }}>{fmtEur(c._fAvg)}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem" }}>{c._fProjs?.length ?? 0}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem" }}>{c._recurring ? "Yes" : "No"}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem" }}>{c.zip || "—"}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem" }}>{c.city || "—"}</TableCell>
                    <TableCell sx={{ fontSize: "0.72rem" }}>{c.country || "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </AccordionDetails>
      </Accordion>
    </Box>
  );
};

export default BIClientsTab;
