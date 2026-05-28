import React, { useEffect, useRef, useState, useCallback } from "react";
import {
  Box, IconButton, Typography, Drawer, Divider, Tooltip,
  List, ListItemButton, ListItemText, CircularProgress, Chip,
} from "@mui/material";
import {
  ZoomIn, ZoomOut, RestartAlt, Close, InfoOutlined, FileDownload,
} from "@mui/icons-material";
import { api } from "../api";
import { useLanguage } from "../i18n/LanguageContext";

// Decode the SVG <title> text. The browser already turns &#45;&gt; into "->"
// when it parses the markup, so textContent is the literal "a0" / "a0->a1".
const titleOf = (g) => {
  const t = g.querySelector(":scope > title");
  return t ? t.textContent.trim() : null;
};

// Legend strip — colours match the rendered SVG (green start circle, orange
// end circle, blue activity box, grey transition) and the old PNG view.
const GraphLegend = ({ t }) => {
  const items = [
    {
      label: t("legendStart") || "Prozessstart",
      icon: <svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="#4CAF50" stroke="#2E7D32" strokeWidth="1.5" /></svg>,
    },
    {
      label: t("legendEnd") || "Prozessende",
      icon: <svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="#FF8C00" stroke="#E65100" strokeWidth="1.5" /><circle cx="8" cy="8" r="4" fill="none" stroke="#E65100" strokeWidth="1" /></svg>,
    },
    {
      label: t("legendActivity") || "Aktivität",
      icon: <svg width="22" height="14" viewBox="0 0 22 14"><rect x="1" y="1" width="20" height="12" rx="2" fill="#E3F2FD" stroke="#42A5F5" strokeWidth="1.5" /></svg>,
    },
    {
      label: t("legendTransition") || "Übergang",
      icon: <svg width="26" height="14" viewBox="0 0 26 14"><line x1="1" y1="7" x2="19" y2="7" stroke="#555" strokeWidth="2" /><polygon points="19,3 26,7 19,11" fill="#555" /></svg>,
    },
  ];
  return (
    <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5, px: 2, py: 0.75, borderTop: "1px solid", borderColor: "divider", bgcolor: "#fafafa", flexShrink: 0 }}>
      <Typography variant="caption" sx={{ fontWeight: 600, color: "text.secondary", mr: 0.5 }}>
        {t("legendTitle") || "Legende"}:
      </Typography>
      {items.map(({ label, icon }) => (
        <Box key={label} sx={{ display: "flex", alignItems: "center", gap: 0.6 }}>
          {icon}
          <Typography variant="caption" sx={{ fontSize: "0.72rem" }}>{label}</Typography>
        </Box>
      ))}
    </Box>
  );
};

const ProcessGraphSvg = ({
  svg,
  graphMeta,
  perspectiveId,
  caseIdLabel,
  startDate,
  endDate,
  onPickCase,
}) => {
  const { t } = useLanguage();
  const idLabel = caseIdLabel || t("caseId") || "Fall";
  const hostRef = useRef(null);
  const containerRef = useRef(null);
  // Single pan/zoom transform applied to the SVG layer: translate(x,y)·scale(s),
  // origin top-left. We manage x/y/scale ourselves (no native scroll) so the
  // zoom-from-centre and centring maths are exact and can't fight a flexbox
  // margin. `view` is screen-space px.
  const [view, setView] = useState({ scale: 1, x: 0, y: 0 });
  const viewRef = useRef(view);
  viewRef.current = view;
  const dragRef = useRef({ active: false, startX: 0, startY: 0, x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  // Natural SVG dimensions (graphviz coordinate units).
  const [dims, setDims] = useState({ w: 0, h: 0 });

  // Fit the diagram into the container and centre it. Returns the view.
  const fitView = useCallback((w, h) => {
    const el = containerRef.current;
    if (!el || !w || !h) return { scale: 1, x: 0, y: 0 };
    const pad = 24;
    const s = Math.min((el.clientWidth - pad) / w, (el.clientHeight - pad) / h, 1) || 1;
    return {
      scale: s,
      x: (el.clientWidth - w * s) / 2,
      y: (el.clientHeight - h * s) / 2,
    };
  }, []);

  // Drill-down panel state
  const [panelOpen, setPanelOpen] = useState(false);
  const [selection, setSelection] = useState(null); // {kind, ...meta}
  const [drillLoading, setDrillLoading] = useState(false);
  const [drillData, setDrillData] = useState(null);
  const [drillError, setDrillError] = useState("");

  const nodes = graphMeta?.nodes || {};
  const edges = graphMeta?.edges || {};

  // ── Inject SVG at its natural size + fit-to-view, centered ─────────────────
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    host.innerHTML = svg || "";
    const svgEl = host.querySelector("svg");
    if (!svgEl) return;

    // Pin the SVG to its intrinsic coordinate size (from viewBox) so node
    // boxes render at a consistent physical size for every perspective —
    // instead of being stretched to the container width.
    let w = 0, h = 0;
    const vb = svgEl.viewBox && svgEl.viewBox.baseVal;
    if (vb && vb.width && vb.height) {
      w = vb.width; h = vb.height;
    } else {
      w = parseFloat(svgEl.getAttribute("width")) || 0;
      h = parseFloat(svgEl.getAttribute("height")) || 0;
    }
    svgEl.setAttribute("width", w);
    svgEl.setAttribute("height", h);
    svgEl.style.width = `${w}px`;
    svgEl.style.height = `${h}px`;
    svgEl.style.maxWidth = "none";
    svgEl.style.display = "block";

    svgEl.querySelectorAll("g.node, g.edge").forEach((g) => {
      g.style.cursor = "pointer";
    });

    setDims({ w, h });
    // Fit-to-view + centre: consistent first-load appearance for every
    // perspective (whole diagram visible, never upscaled past natural size).
    setView(fitView(w, h));
  }, [svg, fitView]);

  // ── Click handler (delegated) ──────────────────────────────────────────────
  const fetchDrill = useCallback(
    async (sel) => {
      setDrillLoading(true);
      setDrillError("");
      setDrillData(null);
      const common = { start_date: startDate || undefined, end_date: endDate || undefined, limit: 500 };
      try {
        let res;
        if (sel.kind === "node") {
          res = await api.get(
            `/pm-db/perspectives/${encodeURIComponent(perspectiveId)}/activity-events`,
            { params: { activity: sel.activity, ...common } }
          );
        } else if (sel.kind === "start" || sel.kind === "end") {
          // Green/orange connector → cases that start/end with this activity.
          res = await api.get(
            `/pm-db/perspectives/${encodeURIComponent(perspectiveId)}/boundary-cases`,
            { params: { activity: sel.activity, boundary: sel.kind, ...common } }
          );
        } else {
          res = await api.get(
            `/pm-db/perspectives/${encodeURIComponent(perspectiveId)}/transition-cases`,
            { params: { from_activity: sel.from, to_activity: sel.to, ...common } }
          );
        }
        setDrillData(res.data);
      } catch (err) {
        setDrillError(err?.response?.data?.detail || err.message || "Drilldown failed");
      } finally {
        setDrillLoading(false);
      }
    },
    [perspectiveId, startDate, endDate]
  );

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const onClick = (e) => {
      // Swallow the click that ends a pan drag so it doesn't open a drilldown.
      if (dragRef.current.moved) return;
      const g = e.target.closest("g.node, g.edge");
      if (!g || !host.contains(g)) return;
      const id = titleOf(g);
      if (!id) return;
      if (g.classList.contains("node") && nodes[id]) {
        const sel = { kind: "node", id, ...nodes[id] };
        setSelection(sel);
        setPanelOpen(true);
        fetchDrill(sel);
      } else if (g.classList.contains("edge") && edges[id]) {
        // edges[id].kind is "transition" | "start" | "end".
        const sel = { id, ...edges[id] };
        setSelection(sel);
        setPanelOpen(true);
        fetchDrill(sel);
      }
    };
    host.addEventListener("click", onClick);
    return () => host.removeEventListener("click", onClick);
  }, [nodes, edges, fetchDrill]);

  // Zoom about a fixed screen point (px relative to the container). Keeps the
  // diagram point currently under that anchor pinned, so the view doesn't drift.
  const zoomAt = (factor, ax, ay) => {
    setView((v) => {
      const next = Math.min(Math.max(v.scale * factor, 0.1), 8);
      const r = next / v.scale;
      return {
        scale: next,
        x: ax - (ax - v.x) * r,
        y: ay - (ay - v.y) * r,
      };
    });
  };

  // Button zoom = about the viewport centre (the requested behaviour).
  const zoomBy = (factor) => {
    const el = containerRef.current;
    if (!el) return;
    zoomAt(factor, el.clientWidth / 2, el.clientHeight / 2);
  };

  // Reset = re-fit the whole diagram to the viewport, centred.
  const reset = () => setView(fitView(dims.w, dims.h));

  const downloadSvg = useCallback(() => {
    if (!svg) return;
    const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "process_graph.svg";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }, [svg]);

  // Wheel zoom about the cursor (standard expectation for fine control).
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const onWheel = (e) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      zoomAt(e.deltaY < 0 ? 1.12 : 0.89, e.clientX - rect.left, e.clientY - rect.top);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  // Drag to pan.
  const onMouseDown = (e) => {
    // Ignore drags that start on a node/edge so clicks still drill down.
    dragRef.current = { active: true, startX: e.clientX, startY: e.clientY, x: viewRef.current.x, y: viewRef.current.y, moved: false };
    setIsDragging(true);
  };
  const onMouseMove = (e) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) dragRef.current.moved = true;
    setView((v) => ({ ...v, x: dragRef.current.x + dx, y: dragRef.current.y + dy }));
  };
  const endDrag = () => {
    dragRef.current.active = false;
    setIsDragging(false);
  };

  return (
    <Box sx={{ width: "100%", flex: 1, minHeight: 0, display: "flex", flexDirection: "column", position: "relative" }}>
      {/* Toolbar */}
      <Box sx={{ position: "absolute", top: 8, right: 8, zIndex: 3, display: "flex", gap: 0.5, bgcolor: "rgba(255,255,255,0.85)", borderRadius: 1, p: 0.25 }}>
        <Tooltip title={t("zoomIn") || "Vergrößern"}><IconButton size="small" onClick={() => zoomBy(1.25)}><ZoomIn fontSize="small" /></IconButton></Tooltip>
        <Tooltip title={t("zoomOut") || "Verkleinern"}><IconButton size="small" onClick={() => zoomBy(0.8)}><ZoomOut fontSize="small" /></IconButton></Tooltip>
        <Tooltip title={t("reset") || "Zurücksetzen"}><IconButton size="small" onClick={reset}><RestartAlt fontSize="small" /></IconButton></Tooltip>
        <Tooltip title={t("downloadSvg") || "SVG herunterladen"}><IconButton size="small" onClick={downloadSvg}><FileDownload fontSize="small" /></IconButton></Tooltip>
      </Box>

      {/* Hint */}
      <Box sx={{ position: "absolute", top: 8, left: 8, zIndex: 3, display: "flex", alignItems: "center", gap: 0.5, bgcolor: "rgba(255,255,255,0.85)", borderRadius: 1, px: 1, py: 0.25 }}>
        <InfoOutlined fontSize="inherit" sx={{ color: "text.secondary" }} />
        <Typography variant="caption" color="text.secondary">
          {t("graphClickHint") || "Klicke auf eine Aktivität oder einen Pfeil für Details"}
        </Typography>
      </Box>

      {/* SVG canvas — a single translate·scale layer we control directly.
          overflow:hidden + drag-to-pan + wheel/﹢﹣ zoom; no native scroll, so
          the centring and zoom-about-point maths can't fight a flex margin. */}
      <Box
        ref={containerRef}
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={endDrag}
        onMouseLeave={endDrag}
        sx={{
          flex: 1,
          minHeight: 0,
          overflow: "hidden",
          position: "relative",
          cursor: isDragging ? "grabbing" : "grab",
          userSelect: "none",
        }}
      >
        <Box
          ref={hostRef}
          sx={{
            position: "absolute",
            top: 0,
            left: 0,
            width: dims.w || "auto",
            height: dims.h || "auto",
            transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`,
            transformOrigin: "0 0",
            "& svg": { display: "block" },
            "& g.node:hover > *": { filter: "brightness(0.93)" },
            "& g.edge:hover path": { strokeOpacity: 0.6 },
          }}
        />
      </Box>

      {/* Legend — mirrors the PNG view (GraphCarousel) for visual parity. */}
      <GraphLegend t={t} />

      {/* Drill-down drawer */}
      <Drawer
        anchor="right"
        open={panelOpen}
        onClose={() => setPanelOpen(false)}
        PaperProps={{ sx: { width: { xs: "100%", sm: 400 }, p: 2 } }}
      >
        <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Typography variant="h6" fontWeight="bold">
            {selection?.kind === "node"
              ? (t("activityDetails") || "Aktivität")
              : selection?.kind === "start"
                ? (t("legendStart") || "Prozessstart")
                : selection?.kind === "end"
                  ? (t("legendEnd") || "Prozessende")
                  : (t("transitionDetails") || "Übergang")}
          </Typography>
          <IconButton onClick={() => setPanelOpen(false)}><Close /></IconButton>
        </Box>
        <Divider sx={{ my: 1.5 }} />

        {selection?.kind === "node" && (
          <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
            {selection.activity}
          </Typography>
        )}
        {selection?.kind === "transition" && (
          <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
            {selection.from} → {selection.to}
            <Chip size="small" label={`dep ${selection.dependency}`} sx={{ ml: 1 }} />
          </Typography>
        )}
        {selection?.kind === "start" && (
          <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
            {(t("startsWith") || "Startet mit")}: {selection.activity}
          </Typography>
        )}
        {selection?.kind === "end" && (
          <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
            {(t("endsWith") || "Endet mit")}: {selection.activity}
          </Typography>
        )}

        {drillLoading && (
          <Box sx={{ display: "flex", justifyContent: "center", py: 3 }}><CircularProgress size={24} /></Box>
        )}
        {drillError && (
          <Typography variant="body2" color="error">{drillError}</Typography>
        )}

        {/* Case list — transitions, start- and end-connectors all return case_ids. */}
        {!drillLoading && !drillError && drillData &&
          (selection?.kind === "transition" || selection?.kind === "start" || selection?.kind === "end") && (
          <>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              {drillData.total_cases?.toLocaleString()} {t("cases") || "Fälle"}
              {selection?.kind === "transition" && drillData.total_transitions != null
                ? ` · ${drillData.total_transitions.toLocaleString()} ${t("transitionsLabel") || "Übergänge"}`
                : ""}
              {drillData.truncated ? ` (${t("showingFirst") || "erste"} ${drillData.case_ids?.length})` : ""}
            </Typography>
            <List dense sx={{ overflowY: "auto" }}>
              {(drillData.case_ids || []).map((cid) => (
                <ListItemButton key={cid} onClick={() => { onPickCase?.(cid); setPanelOpen(false); }}>
                  <ListItemText primary={`${idLabel} ${cid}`} />
                </ListItemButton>
              ))}
            </List>
          </>
        )}

        {!drillLoading && !drillError && drillData && selection?.kind === "node" && (
          <>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              {drillData.total_events?.toLocaleString()} {t("events") || "Ereignisse"} ·{" "}
              {drillData.total_cases?.toLocaleString()} {t("cases") || "Fälle"}
              {drillData.truncated ? ` (${t("showingFirst") || "erste"} ${drillData.events?.length})` : ""}
            </Typography>
            <List dense sx={{ overflowY: "auto" }}>
              {(drillData.events || []).map((ev, i) => (
                <ListItemButton key={`${ev.case_id}-${i}`} onClick={() => { onPickCase?.(ev.case_id); setPanelOpen(false); }}>
                  <ListItemText
                    primary={`${idLabel} ${ev.case_id}`}
                    secondary={ev.timestamp?.replace("T", " ").slice(0, 19)}
                  />
                </ListItemButton>
              ))}
            </List>
          </>
        )}
      </Drawer>
    </Box>
  );
};

export default ProcessGraphSvg;
