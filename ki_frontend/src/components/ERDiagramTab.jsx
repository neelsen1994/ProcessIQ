import React, { useEffect, useRef, useState, useCallback } from "react";
import {
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  IconButton,
  MenuItem,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import CloseIcon from "@mui/icons-material/Close";
import { useLanguage } from "../i18n/LanguageContext";
import { API_BASE_URL as API_BASE } from "../api";

const ERDiagramTab = ({ partnerType }) => {
  const { t } = useLanguage();
  const iframeRef = useRef(null);
  // "declared_fk" (DB-declared foreign keys only) is often near-empty for
  // ERP schemas that don't enforce referential integrity at the DB level —
  // Reiter & Vogt's Postgres schema declares only 2 FKs across 14 tables,
  // so that filter renders 14 isolated boxes with almost no edges, which
  // reads as "not wired to the DB" even though the connection is fine.
  // "data_validated" (relationships inferred from column names AND
  // confirmed by actually checking data overlap) gives a much more
  // representative default view for this kind of schema.
  const [filter, setFilter] = useState("data_validated");
  const [rowLimit, setRowLimit] = useState(100);
  const [iframeKey, setIframeKey] = useState(0);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [selected, setSelected] = useState(null); // { schema, table }
  const [rowsData, setRowsData] = useState(null); // { columns, rows }
  const [rowsLoading, setRowsLoading] = useState(false);
  const [rowsError, setRowsError] = useState(null);
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);

  // Only partners with a non-Postgres source DB need a partner override on
  // the backend; everyone else uses the default PG connection.
  const partnerParam = partnerType === "client_b" ? "client_b" : null;
  const partnerQS = partnerParam ? `&partner=${partnerParam}` : "";

  const iframeSrc = `${API_BASE}/er-diagram/?filter=${filter}&embed_rows=0${partnerQS}`;

  // Reload the iframe when the partner changes so the cached PG diagram
  // doesn't linger while the user is now looking at Client B (or vice versa).
  useEffect(() => {
    setIframeKey((k) => k + 1);
  }, [partnerParam]);

  const loadRows = useCallback(
    async (schema, table, limit) => {
      setRowsLoading(true);
      setRowsError(null);
      setRowsData(null);
      try {
        const url = `${API_BASE}/er-diagram/rows?schema=${encodeURIComponent(
          schema
        )}&table=${encodeURIComponent(table)}&limit=${limit}${partnerQS}`;
        const resp = await fetch(url);
        if (!resp.ok) {
          const txt = await resp.text().catch(() => resp.statusText);
          throw new Error(`${resp.status} ${txt}`);
        }
        const data = await resp.json();
        setRowsData({ columns: data.columns || [], rows: data.rows || [] });
      } catch (err) {
        setRowsError(err.message || String(err));
      } finally {
        setRowsLoading(false);
      }
    },
    [partnerQS]
  );

  useEffect(() => {
    const handler = (event) => {
      const msg = event.data;
      if (!msg || msg.type !== "er-table-click") return;
      setSelected({ schema: msg.schema, table: msg.table });
      setDialogOpen(true);
      setPage(0);
      loadRows(msg.schema, msg.table, rowLimit);
    };
    window.addEventListener("message", handler);
    return () => window.removeEventListener("message", handler);
  }, [loadRows, rowLimit]);

  const handleDownload = () => {
    const url = `${API_BASE}/er-diagram/?filter=${filter}&embed_rows=1&rows=${rowLimit}${partnerQS}`;
    window.open(url, "_blank");
  };

  const handleReload = () => {
    setIframeKey((k) => k + 1);
  };

  const pagedRows = rowsData
    ? rowsData.rows.slice(page * rowsPerPage, page * rowsPerPage + rowsPerPage)
    : [];

  return (
    <Box sx={{ width: "100%", height: "100%", display: "flex", flexDirection: "column" }}>
      <Stack
        direction="row"
        spacing={1}
        alignItems="center"
        sx={{ mb: 1, flexWrap: "wrap" }}
      >
        <TextField
          label={t("erMode")}
          size="small"
          select
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setIframeKey((k) => k + 1);
          }}
          sx={{ minWidth: 240 }}
        >
          <MenuItem value="all">{t("erFilterAll")}</MenuItem>
          <MenuItem value="declared_fk">{t("erFilterDeclared")}</MenuItem>
          <MenuItem value="data_validated">{t("erFilterDataValidated")}</MenuItem>
          <MenuItem value="name_match">{t("erFilterNameMatch")}</MenuItem>
          <MenuItem value="fuzzy_pattern">{t("erFilterFuzzyPattern")}</MenuItem>
        </TextField>
        <TextField
          label={t("erRowLimit")}
          size="small"
          type="number"
          value={rowLimit}
          onChange={(e) => {
            const v = Math.max(1, Math.min(500, Number(e.target.value) || 100));
            setRowLimit(v);
          }}
          sx={{ width: 120 }}
          inputProps={{ min: 1, max: 500 }}
        />
        <Button variant="outlined" size="small" onClick={handleReload}>
          {t("erReload")}
        </Button>
        <Box sx={{ flex: 1 }} />
        <Tooltip title={t("erDownloadTooltip")}>
          <Button
            variant="contained"
            size="small"
            onClick={handleDownload}
            startIcon={<DownloadIcon />}
            sx={{ backgroundColor: "#000" }}
          >
            {t("erDownload")}
          </Button>
        </Tooltip>
      </Stack>

      <Paper
        variant="outlined"
        sx={{ flex: 1, minHeight: 0, overflow: "hidden", position: "relative" }}
      >
        <iframe
          key={iframeKey}
          ref={iframeRef}
          src={iframeSrc}
          title="ER Diagram"
          style={{ width: "100%", height: "100%", border: "none" }}
        />
      </Paper>

      <Dialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        maxWidth="xl"
        fullWidth
        PaperProps={{ sx: { height: "80vh" } }}
      >
        <DialogTitle sx={{ display: "flex", alignItems: "center", pr: 1 }}>
          <Box sx={{ flex: 1 }}>
            {selected ? `${selected.schema}.${selected.table}` : ""}
            {rowsData && (
              <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 2 }}>
                {rowsData.rows.length} {t("erRowsLoaded")}
              </Typography>
            )}
          </Box>
          <IconButton onClick={() => setDialogOpen(false)} size="small">
            <CloseIcon />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers sx={{ p: 0, display: "flex", flexDirection: "column" }}>
          {rowsLoading && (
            <Box sx={{ p: 4, textAlign: "center" }}>
              <CircularProgress size={28} />
            </Box>
          )}
          {rowsError && (
            <Box sx={{ p: 2 }}>
              <Typography color="error">{rowsError}</Typography>
            </Box>
          )}
          {rowsData && !rowsLoading && (
            <TableContainer sx={{ flex: 1 }}>
              <Table size="small" stickyHeader>
                <TableHead>
                  <TableRow>
                    {rowsData.columns.map((c) => (
                      <TableCell
                        key={c}
                        sx={{
                          fontWeight: 600,
                          backgroundColor: "grey.100",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {c}
                      </TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {pagedRows.map((row, idx) => (
                    <TableRow key={idx} hover>
                      {rowsData.columns.map((c) => {
                        const v = row[c];
                        return (
                          <TableCell
                            key={c}
                            sx={{
                              whiteSpace: "nowrap",
                              maxWidth: 300,
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              fontFamily: "monospace",
                              fontSize: 12,
                            }}
                            title={v === null || v === undefined ? "null" : String(v)}
                          >
                            {v === null || v === undefined ? (
                              <em style={{ color: "#aaa" }}>null</em>
                            ) : (
                              String(v)
                            )}
                          </TableCell>
                        );
                      })}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </DialogContent>
        <DialogActions sx={{ justifyContent: "space-between" }}>
          {rowsData ? (
            <TablePagination
              component="div"
              count={rowsData.rows.length}
              page={page}
              onPageChange={(_, p) => setPage(p)}
              rowsPerPage={rowsPerPage}
              onRowsPerPageChange={(e) => {
                setRowsPerPage(parseInt(e.target.value, 10));
                setPage(0);
              }}
              rowsPerPageOptions={[10, 25, 50, 100]}
            />
          ) : (
            <Box />
          )}
          <Button onClick={() => setDialogOpen(false)}>{t("close") || "Close"}</Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default ERDiagramTab;
