import { useState, useRef, useEffect, useCallback } from "react";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import Tooltip from "@mui/material/Tooltip";
import { Plot } from "../plot";
import markdownToHtml from "../utils/markdownToHtml";
import {
  Paper,
  Typography,
  TextField,
  IconButton,
  List,
  ListItem,
  Divider,
  Avatar,
  Box,
  CircularProgress,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
} from "@mui/material";
import SendIcon from "@mui/icons-material/Send";
import SmartToyIcon from "@mui/icons-material/SmartToy";
import PersonIcon from "@mui/icons-material/Person";
import AttachFileIcon from "@mui/icons-material/AttachFile";
import CloseIcon from "@mui/icons-material/Close";
import { useLanguage } from "../i18n/LanguageContext";
import { API_BASE_URL } from "../api";

// ─── Viz spec → Plotly traces ────────────────────────────────────────────────

function vizSpecToPlotly(spec) {
  if (!spec || !spec.data || spec.data.length === 0) return null;
  const { type, title, x, y, series } = spec;

  // Resolve a column name against the actual row keys.
  // Tries exact match first, then case-insensitive, then falls back to the
  // n-th column so the chart still renders when the LLM uses display names
  // instead of the real SQL column aliases.
  const colKeys = Object.keys(spec.data[0] || {});
  const resolveCol = (name, fallbackIndex = 0) => {
    if (!name) return colKeys[fallbackIndex] ?? null;
    if (colKeys.includes(name)) return name;
    const lo = name.toLowerCase();
    return colKeys.find((k) => k.toLowerCase() === lo) ?? colKeys[fallbackIndex] ?? name;
  };

  if (type === "bar" || type === "line") {
    const xCol = resolveCol(x, 0);
    const xVals = spec.data.map((row) => row[xCol]);
    const rawYKeys = Array.isArray(y) ? y : series && series.length > 0 ? series : [y];
    const yKeys = rawYKeys.filter(Boolean).map((k) => resolveCol(k, 1));
    if (yKeys.length === 0) return null;
    const traces = yKeys.map((key) => ({
      type: type === "bar" ? "bar" : "scatter",
      mode: type === "line" ? "lines+markers" : undefined,
      name: key,
      x: xVals,
      y: spec.data.map((row) => {
        const v = row[key];
        const n = parseFloat(v);
        return isNaN(n) ? v : n;
      }),
    }));
    return {
      traces,
      layout: { title, autosize: true, margin: { t: 40, b: 60, l: 60, r: 20 } },
    };
  }

  if (type === "pie") {
    const xCol = resolveCol(x, 0);
    const yCol = resolveCol(y, 1);
    const labels = spec.data.map((row) => row[xCol]);
    const values = spec.data.map((row) => parseFloat(row[yCol]) || 0);
    return {
      traces: [{ type: "pie", labels, values }],
      layout: { title, autosize: true },
    };
  }

  return null;
}

// ─── Render structured message content ───────────────────────────────────────

// Keywords that signal the user explicitly wants a chart/plot.
const VIZ_INTENT_RE = /\b(plot|chart|graph|bar|pie|line|visuali[sz]\w*|diagram(?:m)?|grafik|balken(?:diagramm)?|kreisdiagramm|liniendiagramm|kurve)\b/i;

function wantsVisualization(question) {
  return VIZ_INTENT_RE.test(question || "");
}

function StructuredContent({ structured }) {
  const { type, content, data, visualization_spec, question } = structured;

  const htmlContent = content ? markdownToHtml(content) : "";

  const textBlock = htmlContent ? (
    <Box
      sx={{
        fontSize: "0.875rem",
        lineHeight: 1.65,
        "& h1,& h2,& h3,& h4": { mt: 1.5, mb: 0.5, fontWeight: "bold" },
        "& ul,& ol": { pl: 2.5, mb: 1 },
        "& li": { mb: 0.25 },
        "& code": { fontFamily: "monospace", fontSize: "0.8em", bgcolor: "grey.200", px: 0.5, borderRadius: 0.5 },
        "& pre": { bgcolor: "grey.200", p: 1, borderRadius: 1, overflowX: "auto", fontSize: "0.8em", my: 1 },
        "& table": { borderCollapse: "collapse", width: "100%", fontSize: "0.8em" },
        "& th,& td": { border: "1px solid #ccc", p: "4px 8px" },
        "& th": { bgcolor: "grey.300", fontWeight: "bold" },
        "& strong": { fontWeight: "bold" },
        "& em": { fontStyle: "italic" },
        "& p": { mb: 0.75 },
      }}
      dangerouslySetInnerHTML={{ __html: htmlContent }}
    />
  ) : null;

  // Visualization (bar/line/pie) — only when the user explicitly asked for it.
  if (
    wantsVisualization(question) &&
    visualization_spec &&
    ["bar", "line", "pie"].includes(visualization_spec.type)
  ) {
    const plotly = vizSpecToPlotly(visualization_spec);
    return (
      <>
        {textBlock}
        {plotly && (
          <Box sx={{ mt: 1, width: "100%" }}>
            <Plot
              data={plotly.traces}
              layout={{ ...plotly.layout, height: 280, width: undefined }}
              config={{ displayModeBar: false, responsive: true }}
              style={{ width: "100%" }}
            />
          </Box>
        )}
      </>
    );
  }

  // Table (from viz_spec or data field)
  if (type === "table" || (visualization_spec && visualization_spec.type === "table")) {
    const tableData =
      data ||
      visualization_spec?.data ||
      [];
    const cols = tableData.length > 0 ? Object.keys(tableData[0]) : [];
    // Strip markdown tables from content so the structured MUI table below
    // isn't duplicated by the same table rendered as HTML.
    // Strip every pipe-table line. The old regex required a trailing \n which
    // missed the final row of the table (end of string has no \n). Using $
    // in multiline mode matches end-of-line AND end-of-string.
    const contentWithoutTables = content
      ? content
          .replace(/^\|.*$/gm, "")
          .replace(/\n{3,}/g, "\n\n")
          .trim()
      : "";
    const proseHtml = contentWithoutTables ? markdownToHtml(contentWithoutTables) : "";
    const proseBlock = proseHtml ? (
      <Box
        sx={{
          fontSize: "0.875rem",
          lineHeight: 1.65,
          "& h1,& h2,& h3,& h4": { mt: 1.5, mb: 0.5, fontWeight: "bold" },
          "& ul,& ol": { pl: 2.5, mb: 1 },
          "& li": { mb: 0.25 },
          "& code": { fontFamily: "monospace", fontSize: "0.8em", bgcolor: "grey.200", px: 0.5, borderRadius: 0.5 },
          "& pre": { bgcolor: "grey.200", p: 1, borderRadius: 1, overflowX: "auto", fontSize: "0.8em", my: 1 },
          "& strong": { fontWeight: "bold" },
          "& em": { fontStyle: "italic" },
          "& p": { mb: 0.75 },
        }}
        dangerouslySetInnerHTML={{ __html: proseHtml }}
      />
    ) : null;
    return (
      <>
        {proseBlock}
        {cols.length > 0 && (
          <TableContainer sx={{ mt: 1, maxHeight: 280, overflowX: "auto" }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {cols.map((c) => (
                    <TableCell key={c} sx={{ fontWeight: "bold", fontSize: "0.75rem", whiteSpace: "nowrap" }}>
                      {c}
                    </TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {tableData.slice(0, 50).map((row, i) => (
                  <TableRow key={i} hover>
                    {cols.map((c) => (
                      <TableCell key={c} sx={{ fontSize: "0.75rem" }}>
                        {row[c] ?? ""}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </>
    );
  }

  // text / list / mixed / error → markdown content only
  return textBlock;
}

// ─── ChatbotBox ───────────────────────────────────────────────────────────────

const ChatbotBox = ({ filters } = {}) => {
  const { language, t } = useLanguage();
  const [messages, setMessages] = useState([
    {
      id: 1,
      text: t("chatbotGreeting"),
      sender: "bot",
      timestamp: new Date(),
    },
  ]);
  const [inputValue, setInputValue] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [attachedImage, setAttachedImage] = useState(null); // { file, previewUrl }
  const messagesEndRef = useRef(null);
  const pendingTokensRef = useRef("");
  const rafIdRef = useRef(null);
  const fileInputRef = useRef(null);

  const handleAttachClick = () => fileInputRef.current?.click();

  const handleFileSelected = (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow re-selecting the same file later
    if (!file) return;
    if (attachedImage) URL.revokeObjectURL(attachedImage.previewUrl);
    setAttachedImage({ file, previewUrl: URL.createObjectURL(file) });
  };

  const clearAttachedImage = () => {
    if (attachedImage) URL.revokeObjectURL(attachedImage.previewUrl);
    setAttachedImage(null);
  };

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    return () => {
      if (rafIdRef.current !== null) cancelAnimationFrame(rafIdRef.current);
    };
  }, []);

  const flushPendingTokens = useCallback((botMessageId) => {
    rafIdRef.current = null;
    const chunk = pendingTokensRef.current;
    if (!chunk) return;
    pendingTokensRef.current = "";
    setMessages((prev) =>
      prev.map((m) =>
        m.id === botMessageId
          ? { ...m, text: (m.text || "") + chunk, isLoading: false }
          : m
      )
    );
  }, []);

  const scheduleFlush = useCallback(
    (botMessageId) => {
      if (rafIdRef.current !== null) return;
      rafIdRef.current = requestAnimationFrame(() => flushPendingTokens(botMessageId));
    },
    [flushPendingTokens]
  );

  const handleSendMessage = async () => {
    const question = inputValue.trim();
    if ((question === "" && !attachedImage) || isLoading) return;

    const image = attachedImage;
    const userMessage = {
      id: Date.now(),
      text: question,
      image: image?.previewUrl,
      sender: "user",
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setInputValue("");
    setAttachedImage(null);
    setIsLoading(true);

    const botMessageId = Date.now() + 1;
    setMessages((prev) => [
      ...prev,
      { id: botMessageId, text: "", sender: "bot", timestamp: new Date(), isLoading: true },
    ]);

    try {
      const response = image
        ? await fetch(`${API_BASE_URL}/vision/chat`, {
            method: "POST",
            body: (() => {
              const form = new FormData();
              form.append("image", image.file);
              form.append("question", question);
              form.append("language", language);
              return form;
            })(),
          })
        : await fetch(`${API_BASE_URL}/chat/v2`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              question,
              language,
              perspective_id: filters?.perspective || null,
              partner_type: filters?.partnerType || null,
              start_date: filters?.startDate || null,
              end_date: filters?.endDate || null,
            }),
          });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${response.statusText}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop(); // keep incomplete last line

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          let event;
          try {
            event = JSON.parse(line.slice(6));
          } catch {
            continue;
          }

          if (event.type === "token") {
            // Buffer tokens and flush once per animation frame.
            pendingTokensRef.current += event.content;
            scheduleFlush(botMessageId);
          } else if (event.type === "done") {
            // Drop any buffered tokens — server sends authoritative content here.
            if (rafIdRef.current !== null) {
              cancelAnimationFrame(rafIdRef.current);
              rafIdRef.current = null;
            }
            pendingTokensRef.current = "";
            const structured = {
              type: event.response_type,
              content: event.content,
              data: event.data,
              visualization_spec: event.visualization_spec,
              question,
            };
            setMessages((prev) =>
              prev.map((m) =>
                m.id === botMessageId
                  ? { ...m, text: event.content, structured, isLoading: false }
                  : m
              )
            );
          } else if (event.type === "error") {
            if (rafIdRef.current !== null) {
              cancelAnimationFrame(rafIdRef.current);
              rafIdRef.current = null;
            }
            pendingTokensRef.current = "";
            setMessages((prev) =>
              prev.map((m) =>
                m.id === botMessageId
                  ? { ...m, text: event.content, isLoading: false }
                  : m
              )
            );
          }
        }
      }
    } catch (error) {
      console.error("Chat v2 error:", error);
      const errMsg =
        error.name === "AbortError"
          ? (language === "en" ? "Timeout. Please try again." : "Zeitüberschreitung. Bitte erneut versuchen.")
          : `${language === "en" ? "Connection error" : "Verbindungsfehler"}: ${error.message}`;
      setMessages((prev) =>
        prev.map((m) =>
          m.id === botMessageId ? { ...m, text: errMsg, isLoading: false } : m
        )
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleKeyPress = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSendMessage();
    }
  };

  return (
    <Paper
      elevation={3}
      sx={{ height: "100%", display: "flex", flexDirection: "column", backgroundColor: "background.default" }}
    >
      {/* Header */}
      <Box
        sx={{
          p: 2,
          borderBottom: 1,
          borderColor: "divider",
          backgroundColor: "primary.main",
          color: "white",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <Typography variant="h6" sx={{ display: "flex", alignItems: "center" }}>
          <SmartToyIcon sx={{ mr: 1 }} />
          {t("chatbotTitle")}
        </Typography>
        <Tooltip
          title={
            <Box>
              <Typography sx={{ fontWeight: 700, fontSize: "1.1rem", mb: 1 }}>
                💡 {t("exampleQuestions")}
              </Typography>
              <ul style={{ paddingLeft: "20px", margin: "6px 0", fontSize: "0.95rem" }}>
                <li>{t("exampleQ1")}</li>
                <li>{t("exampleQ2")}</li>
                <li>{t("exampleQ3")}</li>
                <li>{t("exampleQ4")}</li>
              </ul>
            </Box>
          }
          arrow
          placement="left"
        >
          <IconButton size="small" sx={{ color: "white" }}>
            <HelpOutlineIcon />
          </IconButton>
        </Tooltip>
      </Box>

      {/* Messages */}
      <Box sx={{ flex: 1, overflow: "auto", p: 1 }}>
        <List sx={{ width: "100%" }}>
          {messages.map((message) => (
            <ListItem
              key={message.id}
              sx={{
                display: "flex",
                justifyContent: message.sender === "user" ? "flex-end" : "flex-start",
                px: 1,
                alignItems: "flex-start",
              }}
            >
              <Box
                sx={{
                  display: "flex",
                  flexDirection: message.sender === "user" ? "row-reverse" : "row",
                  alignItems: "flex-start",
                  maxWidth: "95%",
                  width: "100%",
                }}
              >
                <Avatar
                  sx={{
                    width: 32,
                    height: 32,
                    mx: 1,
                    mt: 0.5,
                    flexShrink: 0,
                    bgcolor: message.sender === "user" ? "primary.main" : "secondary.main",
                  }}
                >
                  {message.sender === "user" ? <PersonIcon /> : <SmartToyIcon />}
                </Avatar>
                <Paper
                  elevation={1}
                  sx={{
                    p: 1.5,
                    bgcolor: message.sender === "user" ? "primary.light" : "grey.100",
                    color: message.sender === "user" ? "primary.contrastText" : "text.primary",
                    borderRadius:
                      message.sender === "user" ? "18px 18px 4px 18px" : "18px 18px 18px 4px",
                    overflow: "hidden",
                    flexGrow: message.sender === "bot" ? 1 : 0,
                    maxWidth: message.sender === "user" ? "80%" : "100%",
                  }}
                >
                  {message.image && (
                    <Box
                      component="img"
                      src={message.image}
                      alt="attachment"
                      sx={{
                        display: "block",
                        maxWidth: "100%",
                        maxHeight: 220,
                        borderRadius: 1.5,
                        mb: message.text ? 1 : 0,
                      }}
                    />
                  )}
                  {message.isLoading ? (
                    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                      <CircularProgress size={16} />
                      <Typography variant="body2" color="text.secondary">
                        {language === "en" ? "Generating response…" : "Antwort wird generiert…"}
                      </Typography>
                    </Box>
                  ) : message.structured ? (
                    <StructuredContent structured={message.structured} />
                  ) : (
                    <Box
                      sx={{
                        fontSize: "0.875rem",
                        lineHeight: 1.65,
                        "& h1,& h2,& h3,& h4": { mt: 1.5, mb: 0.5, fontWeight: "bold" },
                        "& ul,& ol": { pl: 2.5, mb: 1 },
                        "& li": { mb: 0.25 },
                        "& code": { fontFamily: "monospace", fontSize: "0.8em", bgcolor: "grey.200", px: 0.5, borderRadius: 0.5 },
                        "& pre": { bgcolor: "grey.200", p: 1, borderRadius: 1, overflowX: "auto", fontSize: "0.8em", my: 1 },
                        "& table": { borderCollapse: "collapse", width: "100%", fontSize: "0.8em" },
                        "& th,& td": { border: "1px solid #ccc", p: "4px 8px" },
                        "& strong": { fontWeight: "bold" },
                        "& em": { fontStyle: "italic" },
                        "& p": { mb: 0.75 },
                      }}
                      dangerouslySetInnerHTML={{
                          __html: markdownToHtml(
                            (message.text || "")
                              .split("\n")
                              .filter((l) => !l.trim().startsWith("|"))
                              .join("\n")
                          ),
                        }}
                    />
                  )}
                  <Typography
                    variant="caption"
                    sx={{
                      display: "block",
                      mt: 0.5,
                      fontSize: "0.7rem",
                      textAlign: message.sender === "user" ? "right" : "left",
                      opacity: 0.7,
                      color: message.sender === "user" ? "primary.contrastText" : "text.secondary",
                    }}
                  >
                    {new Date(message.timestamp).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </Typography>
                </Paper>
              </Box>
            </ListItem>
          ))}
          <div ref={messagesEndRef} />
        </List>
      </Box>

      <Divider />

      {/* Attached image preview */}
      {attachedImage && (
        <Box sx={{ px: 1.5, pt: 1.5, display: "flex", alignItems: "center", gap: 1 }}>
          <Box sx={{ position: "relative", display: "inline-block" }}>
            <Box
              component="img"
              src={attachedImage.previewUrl}
              alt="attachment preview"
              sx={{ height: 56, width: 56, objectFit: "cover", borderRadius: 1.5, border: "1px solid", borderColor: "divider" }}
            />
            <IconButton
              size="small"
              onClick={clearAttachedImage}
              sx={{
                position: "absolute",
                top: -8,
                right: -8,
                bgcolor: "background.paper",
                border: "1px solid",
                borderColor: "divider",
                p: 0.25,
                "&:hover": { bgcolor: "grey.200" },
              }}
            >
              <CloseIcon sx={{ fontSize: 14 }} />
            </IconButton>
          </Box>
          <Typography variant="caption" color="text.secondary">
            {attachedImage.file.name}
          </Typography>
        </Box>
      )}

      {/* Input */}
      <Box sx={{ p: 1.5, display: "flex", alignItems: "center" }}>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          hidden
          onChange={handleFileSelected}
        />
        <IconButton onClick={handleAttachClick} disabled={isLoading} sx={{ mr: 0.5 }}>
          <AttachFileIcon />
        </IconButton>
        <TextField
          fullWidth
          variant="outlined"
          placeholder={t("chatPlaceholder")}
          size="small"
          value={inputValue}
          onChange={(e) => setInputValue(e.target.value)}
          onKeyDown={handleKeyPress}
          multiline
          maxRows={3}
          sx={{ mr: 1 }}
        />
        <IconButton
          color="primary"
          onClick={handleSendMessage}
          disabled={(inputValue.trim() === "" && !attachedImage) || isLoading}
        >
          <SendIcon />
        </IconButton>
      </Box>
    </Paper>
  );
};

export default ChatbotBox;
