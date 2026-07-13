import React, { useState, useRef, useEffect } from "react";
import {
  Box, IconButton, Typography, Drawer, Divider,
  Dialog, Tooltip, Paper,
} from "@mui/material";
import {
  ArrowBackIos, ArrowForwardIos, Close,
  ZoomIn, ZoomOut, OpenInFull, RestartAlt, InfoOutlined, FileDownload,
} from "@mui/icons-material";
import markdownToHtml from "../utils/markdownToHtml";
import { useLanguage } from "../i18n/LanguageContext";

// ── Legend definition ──────────────────────────────────────────────────────────
const LEGEND_ITEMS = [
  {
    label: "Prozessstart",
    icon: (
      <svg width="16" height="16" viewBox="0 0 16 16" style={{ flexShrink: 0 }}>
        <circle cx="8" cy="8" r="7" fill="#4CAF50" stroke="#2E7D32" strokeWidth="1.5" />
      </svg>
    ),
  },
  {
    label: "Prozessende",
    icon: (
      <svg width="16" height="16" viewBox="0 0 16 16" style={{ flexShrink: 0 }}>
        <circle cx="8" cy="8" r="7" fill="#FF8C00" stroke="#E65100" strokeWidth="1.5" />
      </svg>
    ),
  },
  {
    label: "Aktivität",
    icon: (
      <svg width="22" height="14" viewBox="0 0 22 14" style={{ flexShrink: 0 }}>
        <rect x="1" y="1" width="20" height="12" rx="2" fill="#E3F2FD" stroke="#42A5F5" strokeWidth="1.5" />
      </svg>
    ),
  },
  {
    label: "Übergang",
    icon: (
      <svg width="26" height="14" viewBox="0 0 26 14" style={{ flexShrink: 0 }}>
        <line x1="1" y1="7" x2="19" y2="7" stroke="#555" strokeWidth="2" />
        <polygon points="19,3 26,7 19,11" fill="#555" />
      </svg>
    ),
  },
];

const GraphLegend = () => (
  <Paper
    elevation={0}
    sx={{
      display: "flex",
      flexWrap: "wrap",
      alignItems: "center",
      gap: 1.5,
      px: 2,
      py: 0.75,
      borderTop: "1px solid",
      borderColor: "divider",
      bgcolor: "background.default",
      flexShrink: 0,
    }}
  >
    <Typography variant="caption" sx={{ fontWeight: 600, color: "text.secondary", mr: 0.5 }}>
      Legende:
    </Typography>
    {LEGEND_ITEMS.map(({ label, icon }) => (
      <Box key={label} sx={{ display: "flex", alignItems: "center", gap: 0.6 }}>
        {icon}
        <Typography variant="caption" sx={{ fontSize: "0.72rem", color: "text.primary" }}>
          {label}
        </Typography>
      </Box>
    ))}
  </Paper>
);

// ── Zoom dialog with pan + scroll-wheel zoom ───────────────────────────────────
const ZoomDialog = ({ open, onClose, imageSrc }) => {
  const [view, setView] = useState({ scale: 1, x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const containerRef = useRef(null);
  const dragRef = useRef({ startX: 0, startY: 0, tx: 0, ty: 0, active: false });
  const viewRef = useRef(view);
  viewRef.current = view;

  useEffect(() => {
    if (open) setView({ scale: 1, x: 0, y: 0 });
  }, [open, imageSrc]);

  // Non-passive wheel listener so we can call preventDefault()
  useEffect(() => {
    if (!open) return;
    const el = containerRef.current;
    if (!el) return;
    const onWheel = (e) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const mx = e.clientX - rect.left - rect.width / 2;
      const my = e.clientY - rect.top - rect.height / 2;
      const { scale, x, y } = viewRef.current;
      const factor = e.deltaY < 0 ? 1.12 : 0.89;
      const newScale = Math.min(Math.max(scale * factor, 0.15), 10);
      const f = newScale / scale;
      setView({ scale: newScale, x: mx - f * (mx - x), y: my - f * (my - y) });
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [open]);

  const onMouseDown = (e) => {
    e.preventDefault();
    const { x, y } = viewRef.current;
    dragRef.current = { startX: e.clientX, startY: e.clientY, tx: x, ty: y, active: true };
    setIsDragging(true);
  };

  const onMouseMove = (e) => {
    if (!dragRef.current.active) return;
    const { startX, startY, tx, ty } = dragRef.current;
    setView((prev) => ({ ...prev, x: tx + (e.clientX - startX), y: ty + (e.clientY - startY) }));
  };

  const onMouseUp = () => {
    dragRef.current.active = false;
    setIsDragging(false);
  };

  const zoomBy = (factor) =>
    setView((v) => ({ ...v, scale: Math.min(Math.max(v.scale * factor, 0.15), 10) }));

  const reset = () => setView({ scale: 1, x: 0, y: 0 });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      fullScreen
      PaperProps={{ sx: { bgcolor: "#1a1a1a", display: "flex", flexDirection: "column" } }}
    >
      {/* Toolbar */}
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 0.5,
          px: 1.5,
          py: 0.75,
          bgcolor: "rgba(0,0,0,0.75)",
          backdropFilter: "blur(4px)",
          flexShrink: 0,
        }}
      >
        <Tooltip title="Vergrößern (+)">
          <IconButton size="small" onClick={() => zoomBy(1.25)} sx={{ color: "white" }}>
            <ZoomIn />
          </IconButton>
        </Tooltip>
        <Tooltip title="Verkleinern (-)">
          <IconButton size="small" onClick={() => zoomBy(0.8)} sx={{ color: "white" }}>
            <ZoomOut />
          </IconButton>
        </Tooltip>
        <Tooltip title="Zurücksetzen">
          <IconButton size="small" onClick={reset} sx={{ color: "white" }}>
            <RestartAlt />
          </IconButton>
        </Tooltip>
        <Typography sx={{ color: "rgba(255,255,255,0.55)", fontSize: "0.78rem", ml: 1, minWidth: 42 }}>
          {Math.round(view.scale * 100)} %
        </Typography>
        <Box sx={{ flex: 1 }} />
        <Tooltip title="Schließen (Esc)">
          <IconButton size="small" onClick={onClose} sx={{ color: "white" }}>
            <Close />
          </IconButton>
        </Tooltip>
      </Box>

      {/* Pan/zoom canvas */}
      <Box
        ref={containerRef}
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
        onMouseLeave={onMouseUp}
        sx={{
          flex: 1,
          overflow: "hidden",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          cursor: isDragging ? "grabbing" : "grab",
          userSelect: "none",
        }}
      >
        <img
          src={imageSrc}
          alt="Prozessgraph Vollbild"
          draggable={false}
          style={{
            transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`,
            transformOrigin: "center center",
            maxWidth: "none",
            display: "block",
            transition: isDragging ? "none" : "transform 0.08s ease-out",
          }}
        />
      </Box>

      {/* Hint bar */}
      <Typography
        sx={{
          textAlign: "center",
          color: "rgba(255,255,255,0.25)",
          fontSize: "0.68rem",
          py: 0.4,
          flexShrink: 0,
        }}
      >
        Mausrad = Zoom · Ziehen = Verschieben
      </Typography>
    </Dialog>
  );
};

// ── Main carousel ──────────────────────────────────────────────────────────────
const GraphCarousel = ({ images }) => {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [zoomOpen, setZoomOpen] = useState(false);
  const { t } = useLanguage();

  const descriptions = t("carouselDescriptions");

  if (!images || images.length === 0) {
    return (
      <Typography variant="body1" color="textSecondary">
        Es wurde kein Diagramm erstellt. Wenden Sie zur Visualisierung Filter an.
      </Typography>
    );
  }

  const nextImage = () => {
    setCurrentIndex((prev) => (prev + 1) % images.length);
    setDrawerOpen(false);
  };

  const prevImage = () => {
    setCurrentIndex((prev) => (prev - 1 + images.length) % images.length);
    setDrawerOpen(false);
  };

  const description = descriptions[currentIndex % descriptions.length];
  const current = images[currentIndex];
  const imageSrc = current.data ? `data:image/png;base64,${current.data}` : current;

  const downloadPng = () => {
    const a = document.createElement("a");
    a.href = imageSrc;
    a.download = images.length > 1 ? `process_graph_${currentIndex + 1}.png` : "process_graph.png";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  return (
    <Box sx={{ width: "100%", flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
      {/* Image area */}
      <Box sx={{ flex: 1, minHeight: 0, position: "relative" }}>
        {/* Scrollable image */}
        <Box
          sx={{
            position: "absolute",
            inset: 0,
            overflowY: "auto",
            overflowX: "auto",
            display: "flex",
            justifyContent: "center",
            alignItems: "flex-start",
          }}
        >
          <img
            src={imageSrc}
            alt={`Prozessgraph ${currentIndex + 1}`}
            style={{ maxWidth: "100%", height: "auto", display: "block", cursor: "zoom-in" }}
            onClick={() => setZoomOpen(true)}
          />
        </Box>

        {/* Top-right controls: zoom + download */}
        <Box sx={{ position: "absolute", top: 8, right: 8, zIndex: 2, display: "flex", gap: 0.5 }}>
          <Tooltip title={t("downloadPng") || "PNG herunterladen"}>
            <IconButton
              size="small"
              onClick={downloadPng}
              sx={{ bgcolor: "rgba(255,255,255,0.85)", "&:hover": { bgcolor: "white" } }}
            >
              <FileDownload fontSize="small" />
            </IconButton>
          </Tooltip>
          <Tooltip title="Vollbild / Zoom">
            <IconButton
              size="small"
              onClick={() => setZoomOpen(true)}
              sx={{ bgcolor: "rgba(255,255,255,0.85)", "&:hover": { bgcolor: "white" } }}
            >
              <OpenInFull fontSize="small" />
            </IconButton>
          </Tooltip>
        </Box>

        {/* Info / description button — top left */}
        <Tooltip title="Diagrammbeschreibung">
          <IconButton
            size="small"
            onClick={() => setDrawerOpen(true)}
            sx={{
              position: "absolute",
              top: 8,
              left: 8,
              zIndex: 2,
              bgcolor: "rgba(255,255,255,0.85)",
              "&:hover": { bgcolor: "white" },
            }}
          >
            <InfoOutlined fontSize="small" />
          </IconButton>
        </Tooltip>

        {/* Counter — bottom centre */}
        {images.length > 1 && (
          <Typography
            variant="caption"
            sx={{
              position: "absolute",
              bottom: 8,
              left: "50%",
              transform: "translateX(-50%)",
              zIndex: 2,
              bgcolor: "rgba(0,0,0,0.5)",
              color: "white",
              px: 1.5,
              py: 0.3,
              borderRadius: 1,
              pointerEvents: "none",
            }}
          >
            {currentIndex + 1} / {images.length}
          </Typography>
        )}

        {/* Nav arrows */}
        {images.length > 1 && (
          <>
            <IconButton
              onClick={prevImage}
              sx={{
                position: "absolute",
                top: "50%",
                left: 8,
                zIndex: 2,
                transform: "translateY(-50%)",
                bgcolor: "rgba(255,255,255,0.7)",
                "&:hover": { bgcolor: "rgba(255,255,255,0.95)" },
              }}
            >
              <ArrowBackIos />
            </IconButton>
            <IconButton
              onClick={nextImage}
              sx={{
                position: "absolute",
                top: "50%",
                right: 8,
                zIndex: 2,
                transform: "translateY(-50%)",
                bgcolor: "rgba(255,255,255,0.7)",
                "&:hover": { bgcolor: "rgba(255,255,255,0.95)" },
              }}
            >
              <ArrowForwardIos />
            </IconButton>
          </>
        )}
      </Box>

      {/* Legend strip */}
      <GraphLegend />

      {/* Zoom dialog */}
      <ZoomDialog open={zoomOpen} onClose={() => setZoomOpen(false)} imageSrc={imageSrc} />

      {/* Description drawer */}
      <Drawer
        anchor="right"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        PaperProps={{
          sx: { width: { xs: "100%", sm: "450px" }, p: 3, backgroundColor: "background.default" },
        }}
      >
        <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Typography variant="h6" fontWeight="bold">
            Beschreibung
          </Typography>
          <IconButton onClick={() => setDrawerOpen(false)}>
            <Close />
          </IconButton>
        </Box>

        <Divider sx={{ my: 2 }} />

        <Box
          sx={{
            overflowY: "auto",
            maxHeight: "calc(100vh - 100px)",
            lineHeight: 1.6,
            "& h1": { fontSize: "1.6rem", fontWeight: "bold", mt: 2, mb: 1 },
            "& h2": { fontSize: "1.3rem", fontWeight: "bold", mt: 2, mb: 1 },
            "& ul": { pl: 3, mb: 2 },
            "& li": { mb: 0.5 },
          }}
          dangerouslySetInnerHTML={{ __html: markdownToHtml(description) }}
        />
      </Drawer>
    </Box>
  );
};

export default GraphCarousel;
