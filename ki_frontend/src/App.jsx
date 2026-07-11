import React, { useState, useEffect, useRef, useCallback, Suspense, lazy } from "react";
import { api, API_BASE_URL } from "./api";
import {
  AppBar,
  Toolbar,
  CircularProgress,
  IconButton,
  Drawer,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Box,
  Card,
  CardContent,
  Typography,
  TextField,
  MenuItem,
  Select,
  Grid,
  Paper,
  Divider,
  Container,
  Button,
  ListItemButton,
  ToggleButton,
  ToggleButtonGroup,
  Tab,
  Tabs,
  Autocomplete,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  Slider,
  Popover,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import markdownToHtml from "./utils/markdownToHtml";
import MenuIcon from "@mui/icons-material/Menu";
import HomeIcon from "@mui/icons-material/Home";

import AccountTreeIcon from "@mui/icons-material/AccountTree";
import AnalyticsIcon from "@mui/icons-material/Analytics";
import FilterAltIcon from "@mui/icons-material/FilterAlt";
import MuiAppBar from './components/MuiAppBar'
import MuiDatePicker from './components/MuiDatePicker'
import MuiDateEnd from './components/MuiDateEnd'
import GraphCarousel from "./components/GraphCarousel";
import ProcessGraphSvg from "./components/ProcessGraphSvg";
import CaseTimeline from "./components/CaseTimeline";

const ChatbotBox = lazy(() => import("./components/ChatbotBox"));
const ERDiagramTab = lazy(() => import("./components/ERDiagramTab"));
const BIDashboardTab = lazy(() => import("./components/BIDashboardTab"));
import BIFilterPanel from "./components/BIFilterPanel";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import { AnalyticsTables } from "./components/AnalyticsTable";
import { useLanguage } from "./i18n/LanguageContext";
import { SIZE_ORDER, CUR_YEAR } from "./components/bi/biUtils";

// Client C is the only legacy MySQL dataset; the sentinel perspective_id
// `legacy_client_c` selects the hard-coded MySQL pipeline. All Postgres-
// onboarded perspectives currently belong to Client A.
const LEGACY_CLIENT_C_ID = "legacy_client_c";
const DEFAULT_PARTNER = "client_a";

// Basic-auth username (forwarded by the edge nginx via /whoami) → the partner
// that demo account is locked to. Logins not listed here (e.g. the admin
// account) keep the unrestricted dropdown.
const PARTNER_BY_LOGIN = {
  reitervogt: "client_a",
  client_d: "client_d",
  falkner: "client_c",
  ahrenfeld: "client_b",
};

const PARTNER_OPTIONS = [
  { value: "client_a", label: "Reiter & Vogt Bau GmbH" },
  { value: "client_d", label: "Client D" },
  { value: "client_c", label: "Falkner Haustechnik GmbH" },
  { value: "client_b", label: "Ahrenfeld Bauservice GmbH" },
];

const partnerOf = (p) =>
  p?.software_partner ||
  (p?.perspective_id === LEGACY_CLIENT_C_ID ? "client_c" : DEFAULT_PARTNER);

const filterPerspectivesByPartner = (perspectives, partner) =>
  partner === "All"
    ? perspectives
    : perspectives.filter((p) => partnerOf(p) === partner);

// The Data Source dropdown only surfaces hand-curated process perspectives
// (pm_* prefix) plus the Client C legacy sentinel. Use this when deriving
// `filters.perspective` so auto-snap can never select a raw fk_* id that
// the user has no way to see in the UI.
const isUserFacingPerspective = (p) =>
  p?.perspective_id?.startsWith("pm_") ||
  p?.perspective_id === "legacy_client_c";

const ProcessMiningDashboard = () => {
  const { language, t } = useLanguage();
  const [images, setImages] = useState([]);
  // Interactive heuristics-net SVG + its sidecar metadata map (node/edge ids
  // → activities/transitions). Present only for hnet + svg output; falls back
  // to `images` (PNG carousel) for dfg/bpmn/pt or legacy raster.
  const [graphSvg, setGraphSvg] = useState("");
  const [graphMeta, setGraphMeta] = useState(null);
  const [graphUrl, setGraphUrl] = useState("");
  const [prompt, setPrompt] = useState("What is earth");
  const [analytics, setAnalytics] = useState(null);
  const [logStats, setLogStats] = useState(null);
  const [loading, setLoading] = useState(false);
  const [parameterCards, setParameterCards] = useState([
    { key: "totalCases", value: "--" },
    { key: "avgDuration", value: "--" },
    { key: "completionRate", value: "--" },
    { key: "filteredPaths", value: "--" },
  ]);
  const [kpiPopoverAnchor, setKpiPopoverAnchor] = useState(null);
  const [kpiPopoverKey, setKpiPopoverKey] = useState(null);
  const [sidebarLeftOpen, setSidebarLeftOpen] = useState(false);
  const [sidebarRightOpen, setSidebarRightOpen] = useState(false);
  const [filters, setFilters] = useState({
    startDate: "",
    endDate: "",
    startActivity: "All",
    endActivity: "All",
    outputFormat: "png",
    visType: "hnet",
    dependencyThreshold: 0.5,
    perspective: LEGACY_CLIENT_C_ID,
    partnerType: DEFAULT_PARTNER,
  });
  const [perspectives, setPerspectives] = useState([]);
  const [perspectivesLoaded, setPerspectivesLoaded] = useState(false);
  const [startActivities, setStartActivities] = useState([]);
  const [endActivities, setEndActivities] = useState([]);
  const [caseIds, setCaseIds] = useState([]);
  const [caseIdsLoading, setCaseIdsLoading] = useState(false);
  const [caseIdsTruncated, setCaseIdsTruncated] = useState(false);
  const [selectedCaseId, setSelectedCaseId] = useState(null); // null = all cases
  const [caseEvents, setCaseEvents] = useState([]); // timeline data for single-case drilldown
  const [graphError, setGraphError] = useState("");
  const [llmInsights, setLlmInsights] = useState("");
  const [reportLoading, setReportLoading] = useState(false);
  const [reportMode, setReportMode] = useState("simple"); // "simple" | "detailed"
  const [graphTab, setGraphTab] = useState(0); // 0: process graph, 1: BI overview, 2: ER diagram
  // Bumped on each Apply Filter so the BI tab refetches even when perspective/dates haven't changed.
  const [biRefreshKey, setBiRefreshKey] = useState(0);

  // BI Dashboard state
  const [biSubTab, setBiSubTab] = useState(0);

  // Reset BI sub-tab when partner changes so the active index always points to a valid tab
  // (Client B has 4 tabs vs Client A's 5).
  useEffect(() => {
    setBiSubTab(0);
  }, [filters.partnerType]);

  // Demo accounts are locked to their own company. The edge nginx exposes the
  // basic-auth username at /whoami; outside the tunnel (VPN access on :5173)
  // the route returns the SPA fallback instead of JSON and nothing is locked.
  const [lockedPartner, setLockedPartner] = useState(null);
  useEffect(() => {
    fetch("/whoami")
      .then((res) =>
        res.ok && res.headers.get("content-type")?.includes("json")
          ? res.json()
          : null
      )
      .then((data) => {
        const partner = PARTNER_BY_LOGIN[data?.user];
        if (partner) {
          setLockedPartner(partner);
          setFilters((prev) => ({ ...prev, partnerType: partner }));
        }
      })
      .catch(() => {});
  }, []);
  const DEFAULT_BI_FILTERS = {
    finance:   { yearRange: [2010, CUR_YEAR], quarters: [1,2,3,4], statuses: [], costCenters: [], ccSources: ["Salaries", "Liabilities"] },
    clients:   { yearRange: [2010, CUR_YEAR], countries: [], custType: "all", sizes: [...SIZE_ORDER], minProjects: 1, minValue: 0 },
    coworkers: { yearRange: [2010, CUR_YEAR], teamNames: [], months: [], statuses: [], prodChartType: "Linie", heatmapMetric: "performance", compMetric: "performance", compAgg: "Mittel" },
    material:  { yearRange: [2010, CUR_YEAR], minMaterial: 0, topNProjects: 20, topNSuppliers: 15, procAgg: "By invoice month", matChartMode: "Gestapelt", matSortBy: "Materialkosten", scatterYAxis: "material_pct", procMetric: "Gesamtbetrag", procShowRolling: true, supplierSortBy: "Gesamtrechnung", supplierChartType: "Gestapelt" },
    sales:     { yearRange: [2010, CUR_YEAR], countries: [], custType: "all", minRevenue: 0, minProjects: 1, topN: 10, sortMetric: "Total Paid (€)", trendAgg: "Summe", trendChartType: "Linie", countryMetric: "paid" },
    // Client B tabs (Firebird-backed service on :8005)
    gFinance:   { yearRange: [2010, CUR_YEAR], quarters: [1,2,3,4], statuses: [], showCumulative: false },
    gClients:   { yearRange: [2010, CUR_YEAR], countries: [], orderStatuses: [], projectStatuses: [], topN: 20 },
    gCoworkers: { yearRange: [2010, CUR_YEAR], costCenters: [] },
    gMaterials: { yearRange: [2010, CUR_YEAR], materialTypes: [], topN: 20 },
    // Client C tabs (CSV-backed service on :8007)
    bBFinance:  { yearRange: [2010, CUR_YEAR], quarters: [1,2,3,4], statuses: [], showCumulative: false },
  };
  const [biFilters, setBiFilters] = useState(DEFAULT_BI_FILTERS);
  const [biOptions, setBiOptions] = useState({
    finance: {}, clients: {}, coworkers: {}, material: {}, sales: {},
    gFinance: {}, gClients: {}, gCoworkers: {}, gMaterials: {},
    bBFinance: {},
  });
  const updateBiFilter = (tabKey, patch) =>
    setBiFilters((prev) => ({ ...prev, [tabKey]: { ...prev[tabKey], ...patch } }));
  const handleBiOptionsReady = (tabKey, opts) => {
    setBiOptions((prev) => ({ ...prev, [tabKey]: { ...prev[tabKey], ...opts } }));
    // Pre-populate multi-select filters with all available options on first data load
    setBiFilters((prev) => {
      const tab = prev[tabKey];
      const patches = {};
      if (tabKey === "finance") {
        if (tab.statuses.length === 0 && opts.statuses?.length)       patches.statuses     = opts.statuses;
        if (tab.costCenters.length === 0 && opts.costCenters?.length) patches.costCenters  = opts.costCenters;
        // Default to last 4 years (matches Streamlit frontend behaviour — avoids including
        // ancient unpaid invoices with 3000+ overdue days in the default view)
        if (opts.yearMax != null && tab.yearRange[0] === 2010) {
          patches.yearRange = [Math.max(opts.yearMin ?? 2010, opts.yearMax - 4), opts.yearMax];
        }
      }
      if (tabKey === "clients" || tabKey === "sales") {
        if (tab.countries.length === 0 && opts.countries?.length) patches.countries = opts.countries;
      }
      if (tabKey === "coworkers") {
        if (tab.statuses.length === 0 && opts.statuses?.length) patches.statuses = opts.statuses;
      }
      if (tabKey === "gFinance") {
        if (tab.statuses.length === 0 && opts.statuses?.length) patches.statuses = opts.statuses;
      }
      if (tabKey === "gClients") {
        // Match Streamlit: countries default to none-selected (= "all"), order/project
        // statuses default to all-selected so unfiltered view shows everything.
        if (tab.orderStatuses.length === 0 && opts.orderStatuses?.length)
          patches.orderStatuses = opts.orderStatuses;
        if (tab.projectStatuses.length === 0 && opts.projectStatuses?.length)
          patches.projectStatuses = opts.projectStatuses;
      }
      if (tabKey === "gCoworkers") {
        if (tab.costCenters.length === 0 && opts.costCenters?.length) patches.costCenters = opts.costCenters;
      }
      if (tabKey === "gMaterials") {
        if (tab.materialTypes.length === 0 && opts.materialTypes?.length) patches.materialTypes = opts.materialTypes;
      }
      if (tabKey === "bBFinance") {
        if (tab.statuses.length === 0 && opts.statuses?.length) patches.statuses = opts.statuses;
      }
      return Object.keys(patches).length
        ? { ...prev, [tabKey]: { ...tab, ...patches } }
        : prev;
    });
  };

  const [splitRatio, setSplitRatio] = useState(0.75);
  const splitContainerRef = useRef(null);
  const draggingRef = useRef(false);

  const [horizSplitRatio, setHorizSplitRatio] = useState(0.7);
  const horizSplitContainerRef = useRef(null);
  const horizDraggingRef = useRef(false);

  const handleSplitMouseDown = useCallback((e) => {
    e.preventDefault();
    draggingRef.current = true;
    document.body.style.cursor = "ns-resize";
    document.body.style.userSelect = "none";
  }, []);

  const handleHorizSplitMouseDown = useCallback((e) => {
    e.preventDefault();
    horizDraggingRef.current = true;
    document.body.style.cursor = "ew-resize";
    document.body.style.userSelect = "none";
  }, []);

  useEffect(() => {
    const handleMove = (e) => {
      if (draggingRef.current && splitContainerRef.current) {
        const rect = splitContainerRef.current.getBoundingClientRect();
        const ratio = (e.clientY - rect.top) / rect.height;
        setSplitRatio(Math.min(0.9, Math.max(0.1, ratio)));
      }
      if (horizDraggingRef.current && horizSplitContainerRef.current) {
        const rect = horizSplitContainerRef.current.getBoundingClientRect();
        const ratio = (e.clientX - rect.left) / rect.width;
        setHorizSplitRatio(Math.min(0.9, Math.max(0.25, ratio)));
      }
    };
    const handleUp = () => {
      if (!draggingRef.current && !horizDraggingRef.current) return;
      draggingRef.current = false;
      horizDraggingRef.current = false;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
    window.addEventListener("mousemove", handleMove);
    window.addEventListener("mouseup", handleUp);
    return () => {
      window.removeEventListener("mousemove", handleMove);
      window.removeEventListener("mouseup", handleUp);
    };
  }, []);

  useEffect(() => {
    api
      .get("/pm-db/perspectives/")
      .then((res) => setPerspectives(res.data?.perspectives || []))
      .catch((err) => console.warn("Failed to load perspectives:", err))
      .finally(() => setPerspectivesLoaded(true));
  }, []);

  // Keep the data-source selection consistent with the chosen software
  // partner: if the current perspective doesn't belong to the partner,
  // snap to the first one that does (or clear it when the partner has no
  // perspectives onboarded yet). Wait until perspectives have loaded —
  // otherwise we'd briefly clear `filters.perspective` to "" on mount and
  // wipe the activities dropdowns before the first valid perspective is
  // chosen.
  useEffect(() => {
    if (!perspectivesLoaded) return;
    const allowed = filterPerspectivesByPartner(perspectives, filters.partnerType)
      .filter(isUserFacingPerspective);
    const allowedIds = allowed.map((p) => p.perspective_id);
    if (filters.perspective && allowedIds.includes(filters.perspective)) return;
    const next = allowedIds[0] || "";
    if (next !== filters.perspective) {
      setFilters((prev) => ({ ...prev, perspective: next }));
    }
  }, [filters.partnerType, filters.perspective, perspectives, perspectivesLoaded]);

  // Re-load start/end activity options whenever the selected perspective changes.
  useEffect(() => {
    if (!filters.perspective) return;
    let cancelled = false;
    api
      .get(
        `/pm-db/perspectives/${encodeURIComponent(
          filters.perspective
        )}/activities`
      )
      .then((res) => {
        if (cancelled) return;
        const starts = res.data?.start_activities || [];
        const ends = res.data?.end_activities || [];
        setStartActivities(starts);
        setEndActivities(ends);
        // Reset selection if no longer valid for this perspective.
        setFilters((prev) => ({
          ...prev,
          startActivity: starts.includes(prev.startActivity) ? prev.startActivity : "All",
          endActivity: ends.includes(prev.endActivity) ? prev.endActivity : "All",
        }));
      })
      .catch((err) => {
        if (cancelled) return;
        console.warn("Failed to load activities:", err);
        setStartActivities([]);
        setEndActivities([]);
      });
    return () => {
      cancelled = true;
    };
  }, [filters.perspective]);

  // Re-load available case IDs whenever perspective or date range changes.
  useEffect(() => {
    if (!filters.perspective) return;
    let cancelled = false;
    setCaseIdsLoading(true);
    api
      .get(`/pm-db/perspectives/${encodeURIComponent(filters.perspective)}/case-ids`, {
        params: {
          start_date: filters.startDate || undefined,
          end_date: filters.endDate || undefined,
        },
      })
      .then((res) => {
        if (cancelled) return;
        const ids = res.data?.case_ids || [];
        setCaseIds(ids);
        setCaseIdsTruncated(Boolean(res.data?.truncated));
        // Drop the current selection if it is no longer present.
        setSelectedCaseId((prev) => (prev && ids.includes(prev) ? prev : null));
      })
      .catch((err) => {
        if (cancelled) return;
        console.warn("Failed to load case IDs:", err);
        setCaseIds([]);
        setCaseIdsTruncated(false);
      })
      .finally(() => {
        if (!cancelled) setCaseIdsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [filters.perspective, filters.startDate, filters.endDate]);

  useEffect(() => {
    console.log("Updated startDate:", filters.startDate);
    console.log("Updated endDate:", filters.endDate);
    console.log("Updated Vistype:", filters.visType);
  }, [filters.startDate, filters.endDate, filters.visType]);

  // Fetch process mining data. `overrides` lets a control (e.g. the
  // dependency-threshold slider) re-render with a just-committed value without
  // waiting for the async setFilters to settle.
  const fetchProcessMiningData = async (overrides = {}) => {
    const effThreshold =
      overrides.dependencyThreshold ?? filters.dependencyThreshold;
    setLlmInsights("");
    setGraphError("");
    setLoading(true);
    // Bump the BI tab refresh key so BIOverviewTab refetches on every click,
    // even if perspective/dates didn't change.
    setBiRefreshKey((k) => k + 1);
    try {
      console.log("Request body:", {
        start_date: filters.startDate || null,
        end_date: filters.endDate || null,
        start_activity: filters.startActivity === "All" ? null : filters.startActivity,
        end_activity: filters.endActivity === "All" ? null : filters.endActivity,
        output_format: filters.outputFormat,
        vis_type: filters.visType,
        perspective_id: filters.perspective,
      });

      // The interactive renderer needs SVG + the sidecar metadata map, which
      // only the hnet path produces. For single-case drilldown the backend
      // forces a DFG, and dfg/bpmn/pt stay on the PNG carousel — so request
      // SVG only for the merged hnet view.
      const wantInteractive = filters.visType === "hnet" && !selectedCaseId;
      const response = await api.post(
        "/pm-db-visualization/",
        {
          start_date: filters.startDate || null,
          end_date: filters.endDate || null,
          start_activity:
            filters.startActivity === "All" ? null : filters.startActivity,
          end_activity:
            filters.endActivity === "All" ? null : filters.endActivity,
          output_format: wantInteractive ? "svg" : filters.outputFormat,
          vis_type: filters.visType,
          perspective_id: filters.perspective,
          case_ids: selectedCaseId ? [selectedCaseId] : null,
          dependency_threshold: effThreshold,
        }
      );

      const analyticsData = response.data.analytics;

      // Interactive SVG response (hnet): store svg + meta, clear the PNG list.
      if (response.data.svg) {
        setGraphSvg(response.data.svg);
        setGraphMeta(response.data.graph_meta || null);
        setImages([]);
      } else {
        setGraphSvg("");
        setGraphMeta(null);
        const imgs = response.data.images
        ? response.data.images.map(img => `data:image/png;base64,${img}`)
        : response.data.image
          ? [`data:image/png;base64,${response.data.image}`]
          : [];
        setImages(imgs);
      }
      // Single-case drilldown payload: when present, the timeline view replaces
      // the merged process graph in the process-graph tab.
      setCaseEvents(
        response.data?.single_case && Array.isArray(response.data?.case_events)
          ? response.data.case_events
          : []
      );

      //setGraphUrl(`data:image/png;base64,${base64Image}`);
      //const imageUrl = URL.createObjectURL(response.data);          here changed
      //setGraphUrl(imageUrl);                                        here changed
      const totalCases = analyticsData?.performance_metrics?.total_cases || 0;
      const averageDuration = analyticsData?.performance_metrics?.average_case_duration || 0;
      const completionRate = analyticsData?.completion_rate ?? null;
      const loopCount = analyticsData?.loops?.length || 0;
      setParameterCards([
        { key: "totalCases", value: totalCases.toString() },
        { key: "avgDuration", value: `${Math.round(averageDuration)} ${t("daysUnit")}` },
        { key: "completionRate", value: completionRate !== null ? `${completionRate}%` : "--" },
        { key: "filteredPaths", value: loopCount.toString() },
      ]);
      const newPrompt = language === "en"
        ? `Analyze the process model from the Heuristics Miner results with the following metrics:\n\n- Total cases: ${totalCases}\n- Average case duration: ${Math.round(averageDuration)} days\n- Completion rate (Abschlussquote): ${completionRate !== null ? completionRate + "%" : "n/a"}\n- Repetitions (Loops): ${loopCount}\n\nExplain in simple English words how well the activities work together, what share of cases follow the expected process, and how the process can be improved.`
        : `Analysiere Prozessmodell aus Ergebnissen des Heuristics Miners mit folgenden Metriken:\n\n- Gesamtanzahl der Fälle: ${totalCases}\n- Durchschnittliche Falldauer: ${Math.round(averageDuration)} Tage\n- Abschlussquote: ${completionRate !== null ? completionRate + "%" : "k. A."}\n- Wiederholungen (Loops): ${loopCount}\n\nErkläre auf Deutsch in einfachen Worten, wie gut die Aktivitäten zusammenarbeiten, wie hoch der Anteil der Fälle ist, die dem erwarteten Prozess folgen, und wie der Prozess verbessert werden kann.`;
      //const newPrompt = `Analyze the process model from the Heuristics Miner results with the following metrics:\n\n- Total number of cases: ${totalCases}\n- Average case duration: ${Math.round(averageDuration)} Tage\n- Number of bottlenecks: ${bottlenecksCount}\n- Repetitions (Loops): ${loopCount}\n\nExplain in simple words, how well the activities work together, whether there are bottlenecks, and how the process can be improved.`;
      console.log("New-prompt local var for LLM:", newPrompt);
      //setPrompt(`Analysiere Prozessmodell aus Ergebnissen des Heuristics Miners mit folgenden Metriken:\n\n- Gesamtanzahl der Fälle: ${totalCases}\n- Durchschnittliche Falldauer: ${Math.round(averageDuration)} Tage\n- Anzahl der Engpässe: ${bottlenecksCount}\n- Wiederholungen (Loops): ${loopCount}\n\nErkläre auf Deutsch in einfachen Worten, wie gut die Aktivitäten zusammenarbeiten, ob es Engpässe gibt und wie der Prozess verbessert werden kann.`);
      //console.log("Prompt for LLM:", prompt);
      
      //const response_2 = await fetch("http://localhost:7000/generate", {
      //  method: "POST",
      //  headers: { "Content-Type": "application/json" },
      //  body: JSON.stringify({ prompt: newPrompt }),
      //});
//
      //const fullText = await response_2.text(); // no stream, just the full thing
      //const words = fullText.split(/\s+/);
      //
      //for (const word of words) {
      //  setLlmInsights(prev => prev + word + " ");
      //  await new Promise(resolve => setTimeout(resolve, 50)); // delay between words
      //}
//
      //setLoading(false);

      // Auto-call to /generate disabled — user now triggers reports explicitly
      // via the "Bericht erstellen" button (which calls /pm-report/).
      /*
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 30000); // 30s timeout

      const response_2 = await fetch("http://localhost:7000/generate", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-cache",
          "Connection": "keep-alive",
        },
        body: JSON.stringify({ prompt: newPrompt }),
        signal: controller.signal,
      });

      clearTimeout(timeoutId);

      if (!response_2.ok) {
        throw new Error(`HTTP error! status: ${response_2.status}`);
      }

      if (!response_2.body) {
        throw new Error("ReadableStream not supported in this browser");
      }

      const reader = response_2.body.getReader();
      const decoder = new TextDecoder();
      let partialText = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          console.log("Stream completed successfully");
          break;
        }

        const chunk = decoder.decode(value, { stream: true });
        console.log("Received raw chunk:", chunk);

        const lines = chunk.split("\n");
        console.log("Received LINES:", lines);
        for (const line of lines) {
          if (line.startsWith("data: ")) {
            const escapedData = line.slice(6);
            const data = escapedData.replace(/\\n/g, '\n');
            console.log("Sliced data:", data);

            if (data === "[DONE]") {
              console.log("Stream ended with DONE signal");
              continue;
            }
            if (data.startsWith("[ERROR]")) {
              throw new Error(data.slice(7));
            }

            partialText += data;

            if (data) {
              setLlmInsights(prev => prev + data);
            }
          }
        }

        await new Promise(resolve => setTimeout(resolve, 20));
      }
      */
    } catch (error) {
      console.error("Error fetching process mining data:", error);
      const detail =
        error?.response?.data?.detail ||
        error?.message ||
        "Unknown error";
      // Reset graph and surface the backend-supplied reason in the graph
      // pane itself (not the AI insights section).
      setImages([]);
      setGraphSvg("");
      setGraphMeta(null);
      setCaseEvents([]);
      setGraphError(detail);
    } finally {
      setLoading(false);
    }
  };

  const fetchReport = async () => {
    setLlmInsights("");
    setReportLoading(true);
    try {
      const isBiTab     = graphTab === 1;
      const isClientB = filters.partnerType === "client_b";

      // Client B PM perspectives (pm_client_b_*) flow through the standard /pm-report/
      // endpoint — same dispatch as Client A, just hits Firebird under the hood.
      // /client-b-bi-report/ is reserved for the BI overview sub-tabs.
      let url, body;
      if (isClientB && isBiTab) {
        url = `${API_BASE_URL}/client-b-bi-report/`;
        body = JSON.stringify({
          language,
          bi_sub_tab: biSubTab,
          audience: reportMode,
          mode: reportMode,
        });
      } else if (isBiTab) {
        url = `${API_BASE_URL}/bi-report/`;
        body = JSON.stringify({ language, bi_sub_tab: biSubTab });
      } else {
        url = `${API_BASE_URL}/pm-report/`;
        body = JSON.stringify({
          perspective_id: filters.perspective,
          start_date: filters.startDate || null,
          end_date: filters.endDate || null,
          include_bi: false,
          stream_narrative: true,
          audience: reportMode,
          mode: reportMode,
          language,
        });
      }
      const resp = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "text/event-stream" },
        body,
      });
      if (!resp.ok || !resp.body) {
        const txt = await resp.text().catch(() => resp.statusText);
        throw new Error(`Report endpoint failed: ${resp.status} ${txt}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunk = decoder.decode(value, { stream: true });
        for (const line of chunk.split("\n")) {
          if (!line.startsWith("data: ")) continue;
          const raw = line.slice(6);
          const data = raw.replace(/\\n/g, "\n");
          if (data === "[DONE]") continue;
          if (data.startsWith("[ERROR]")) throw new Error(data.slice(7));
          setLlmInsights((prev) => prev + data);
        }
      }
    } catch (err) {
      console.error("Report error:", err);
      setLlmInsights((prev) => prev + `\n\n**${t("error")}:** ${err.message}`);
    } finally {
      setReportLoading(false);
    }
  };

  // Friendly name for the active perspective's case id (e.g. "Rechnungsnummer")
  // — used by both the Case-ID dropdown and the graph drill-down side panel.
  const caseIdLabel =
    perspectives.find((p) => p.perspective_id === filters.perspective)?.case_id_label ||
    t("caseId") ||
    "Fall-ID";

  // Parameter cards data
  //const parameterCards = [
  //  { title: "Total Cases", value: "----" ? logStats : "762" },
  //  { title: "Avg. Duration", value: "181 days" },
  //  { title: "Bottlenecks", value: "3" },
  //  { title: "Filtered Paths", value: "12" },
  //];

  return (
    <Container 
      maxWidth={false} // Disables default maxWidth
      disableGutters 
      sx={{
        overflowY: "scroll",  // instead of "auto"
        width: "100vw",  // Full viewport width
        height: "100vh", // Full viewport height
        minHeight: "100vh",
        display: "flex",
        flexDirection: "column",
        padding: 0,      // Remove padding
        margin: 0,       // Remove margin
         // Optional: Use flexbox for centering children
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: "white" // Optional: Just for visibility
      }}
    >

      <Drawer
        anchor="right" // this makes it slide in from the right
        open={sidebarRightOpen}
        onClose={() => setSidebarRightOpen(false)}
        sx={{ '& .MuiDrawer-paper': { width: 300, p: 2 } }}
      >
        <Toolbar />
        <Typography sx={{ py: 0 }} variant="h6" gutterBottom>
          {t("filters")}
        </Typography>
        <Divider sx={{ mb: 4 }} />

        <TextField
          fullWidth
          label={t("softwarePartner")}
          value={filters.partnerType}
          onChange={(e) => setFilters({ ...filters, partnerType: e.target.value })}
          size="small"
          select
          disabled={!!lockedPartner}
          sx={{ mb: 2 }}
        >
          {!lockedPartner && <MenuItem value="All">{t("all")}</MenuItem>}
          {(lockedPartner
            ? PARTNER_OPTIONS.filter((o) => o.value === lockedPartner)
            : PARTNER_OPTIONS
          ).map((o) => (
            <MenuItem key={o.value} value={o.value}>
              {o.label}
            </MenuItem>
          ))}
        </TextField>

        {/* PM filters — only on the Workflow tab. */}
        {graphTab === 0 && (
        <Accordion disableGutters elevation={0} defaultExpanded sx={{ mt: 1, '&:before': { display: 'none' } }}>
          <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0 }}>
            <Typography variant="subtitle2">{t("pmFilters")}</Typography>
          </AccordionSummary>
          <AccordionDetails sx={{ px: 0, pt: 1 }}>
            <Box sx={{ display: "flex", flexDirection: "column", gap: 1, mb: 2 }}>
              <MuiDatePicker filters={filters} setFilters={setFilters} myLabel={t("startDate")} />
              <MuiDateEnd filters={filters} setFilters={setFilters} myLabel={t("endDate")} />
            </Box>

            {(() => {
              const visiblePerspectives = filterPerspectivesByPartner(
                perspectives,
                filters.partnerType
              ).filter(isUserFacingPerspective);
              const hasOptions = visiblePerspectives.length > 0;
              return (
                <TextField
                  fullWidth
                  label={t("dataSource")}
                  value={hasOptions ? filters.perspective : ""}
                  onChange={(e) => setFilters({ ...filters, perspective: e.target.value })}
                  size="small"
                  select
                  disabled={!hasOptions}
                  helperText={hasOptions ? undefined : t("noDataSourceForPartner")}
                  sx={{ mb: 2 }}
                >
                  {visiblePerspectives.map((p) => (
                    <MenuItem key={p.perspective_id} value={p.perspective_id}>
                      {p.label}
                      {p.activity_table_count
                        ? ` · ${p.activity_table_count} ${language === "en" ? "tables" : "Tabellen"}`
                        : ""}
                    </MenuItem>
                  ))}
                </TextField>
              );
            })()}

            <TextField
              fullWidth
              label={t("chartType")}
              value={filters.visType}
              onChange={(e) => setFilters({ ...filters, visType: e.target.value })}
              size="small"
              select
              sx={{ mb: 2 }}
            >
              <MenuItem value="hnet">{t("chartHnet")}</MenuItem>
              <MenuItem value="dfg">{t("chartDfg")}</MenuItem>
            </TextField>

            {/* Dependency-threshold slider — only meaningful for the
                interactive Heuristics-Net. Higher = hide weaker connections.
                Re-renders on release (onChangeCommitted). */}
            {filters.visType === "hnet" && (
              <Box sx={{ mb: 2, px: 0.5 }}>
                <Typography variant="caption" color="text.secondary">
                  {t("dependencyThreshold") || "Abhängigkeitsschwelle"}: {filters.dependencyThreshold.toFixed(2)}
                </Typography>
                <Slider
                  size="small"
                  min={0}
                  max={1}
                  step={0.05}
                  value={filters.dependencyThreshold}
                  onChange={(_, v) => setFilters((p) => ({ ...p, dependencyThreshold: v }))}
                  onChangeCommitted={(_, v) => {
                    if (filters.perspective) fetchProcessMiningData({ dependencyThreshold: v });
                  }}
                  valueLabelDisplay="auto"
                  sx={{ mt: 1 }}
                />
                <Typography variant="caption" color="text.secondary" sx={{ display: "block", lineHeight: 1.3 }}>
                  {t("dependencyThresholdHint") || "Höher = nur dominante Übergänge anzeigen."}
                </Typography>
              </Box>
            )}

            <TextField
              fullWidth
              label={t("startActivity")}
              value={selectedCaseId ? "All" : filters.startActivity}
              onChange={(e) => setFilters({ ...filters, startActivity: e.target.value })}
              size="small"
              select
              disabled={Boolean(selectedCaseId)}
              sx={{ mb: 2 }}
            >
              <MenuItem value="All">{t("all")}</MenuItem>
              {startActivities.map((act) => (
                <MenuItem key={`start-${act}`} value={act}>
                  {act.replace(/\b\w/g, (c) => c.toUpperCase())}
                </MenuItem>
              ))}
            </TextField>

            <TextField
              fullWidth
              label={t("endActivity")}
              value={selectedCaseId ? "All" : filters.endActivity}
              onChange={(e) => setFilters({ ...filters, endActivity: e.target.value })}
              size="small"
              select
              disabled={Boolean(selectedCaseId)}
              sx={{ mb: 1 }}
            >
              <MenuItem value="All">{t("all")}</MenuItem>
              {endActivities.map((act) => (
                <MenuItem key={`end-${act}`} value={act}>
                  {act.replace(/\b\w/g, (c) => c.toUpperCase())}
                </MenuItem>
              ))}
            </TextField>
          </AccordionDetails>
        </Accordion>
        )}

        {graphTab === 1 && (
          <BIFilterPanel
            biSubTab={biSubTab}
            biFilters={biFilters}
            updateBiFilter={updateBiFilter}
            biOptions={biOptions}
            partnerType={filters.partnerType}
          />
        )}

        {/* Apply button inside the drawer — same action as the top toolbar's
            Apply/Refresh, so users can tweak filters and apply in place. Shown
            only where there are filters to apply (Workflow + BI tabs). */}
        {(graphTab === 0 || graphTab === 1) && (
          <Button
            fullWidth
            variant="contained"
            onClick={() => { fetchProcessMiningData(); setSidebarRightOpen(false); }}
            disabled={loading}
            sx={{ mt: 3, backgroundColor: "#000000" }}
          >
            {loading ? <CircularProgress size={24} sx={{ color: "white" }} /> : t("applyFilter")}
          </Button>
        )}
      </Drawer>




      {/* Sidebar Navigation */}
      <Drawer
        open={sidebarLeftOpen}
        onClose={() => setSidebarLeftOpen(false)}
        sx={{flexShrink: 0 }}
      >
        <Toolbar sx={{width: 240}}/>
        <List>
          {[
            { text: t("home"), icon: <HomeIcon /> },
            { text: t("processMining"), icon: <AccountTreeIcon /> },
            { text: t("reports"), icon: <AnalyticsIcon /> },
          ].map((item) => (
            <ListItem key={item.text}>
              <ListItemButton>
                <ListItemIcon>{item.icon}</ListItemIcon>
                <ListItemText primary={item.text} />
              </ListItemButton>  
            </ListItem>
          ))}
        </List>
      </Drawer>

      {/* Main Content */}
      <Box position="fixed" sx={{width: "100%", top:0, left:0, zIndex: 10, backgroundColor: "white"}}>
        {/* AppBar with Filter Toggle */}
  
        
        <MuiAppBar sidebarLeftOpen={sidebarLeftOpen} setSidebarLeftOpen={setSidebarLeftOpen}></MuiAppBar>
        {/* Filter Panel (Top-Right) */}
        <Paper
          sx={{
            px: 2,
            py: 0.5,
            display: "flex",
            gap: 1.5,
            alignItems: "center",
            justifyContent: "flex-end",
          }}
        >
          <IconButton size="small" onClick={() => setSidebarRightOpen(true)}>
            <FilterAltIcon />
          </IconButton>
          <Button size="small" variant="contained" onClick={fetchProcessMiningData} sx={{backgroundColor: "#000000", width: "180px"}}>{loading ? <CircularProgress size={20} /> : t("applyFilter")}</Button>
          <Button size="small" variant="outlined" onClick={fetchReport} disabled={reportLoading} sx={{ ml: 1, width: "180px" }}>{reportLoading ? <CircularProgress size={20} /> : t("createReport")}</Button>

        </Paper>
      </Box>

      <Box ref={horizSplitContainerRef} sx={{ flex: 1, p: 1, mt: { xs: "108px", md: "116px" }, width: "98%", maxWidth: "none", mx: "auto", overflowY: "auto", borderRadius: 2, boxShadow: 3, backgroundColor: "#f1f1f1", display: "flex", flexDirection: "row"}}>
        {/* Left Section — resizable */}
        <Box sx={{ flex: horizSplitRatio, minWidth: 0, display: "flex", flexDirection: "column", overflowY: "auto"}}>
          {/* Resizable split: Graph Visualization + KI-gestützte Erkenntnisse */}
          <Box
            ref={splitContainerRef}
            sx={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0, mb: 1 }}
          >
          {/* Graph Visualization — tabs: process graph | ER diagram */}
          <Paper sx={{ p: 1, flex: splitRatio, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden" }}>
            <Box sx={{ display: "flex", alignItems: "center", gap: 2, mb: 1, borderBottom: 1, borderColor: "divider" }}>
              <Tabs
                value={graphTab}
                onChange={(_, v) => setGraphTab(v)}
                sx={{ minHeight: 36, flex: 1 }}
              >
                <Tab label={t("tabProcessGraph")} sx={{ textTransform: "none", minHeight: 36 }} />
                <Tab label={t("tabBiOverview")} sx={{ textTransform: "none", minHeight: 36 }} />
                <Tab label={t("tabErDiagram")} sx={{ textTransform: "none", minHeight: 36 }} />
              </Tabs>
              {graphTab === 0 && (
                <Autocomplete
                  size="small"
                  options={caseIds}
                  value={selectedCaseId}
                  loading={caseIdsLoading}
                  onChange={(_, v) => setSelectedCaseId(v)}
                  sx={{ width: 240, mb: 0.5 }}
                  renderInput={(params) => (
                    <TextField
                      {...params}
                      label={caseIdLabel}
                      placeholder={t("allCases") || "Alle Fälle"}
                      InputProps={{
                        ...params.InputProps,
                        endAdornment: (
                          <>
                            {caseIdsLoading ? <CircularProgress color="inherit" size={16} /> : null}
                            {params.InputProps.endAdornment}
                          </>
                        ),
                      }}
                    />
                  )}
                  noOptionsText={
                    caseIdsTruncated
                      ? (t("caseIdTruncatedNoOpts") || "Keine Treffer (Liste gekürzt)")
                      : (t("noCases") || "Keine Fälle")
                  }
                />
              )}
            </Box>
            <Box sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
              {graphTab === 0 && (
                <Box sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", p: 1 }}>
                  {/* Parameter Cards */}
                  <Grid container spacing={1} sx={{ mb: 1, flex: "0 0 auto" }}>
                    {parameterCards.map((card) => (
                      <Grid key={card.key} size={{ xs: 6, sm: 6, md: 3 }}>
                        <Card
                          variant="outlined"
                          onClick={(e) => { setKpiPopoverAnchor(e.currentTarget); setKpiPopoverKey(card.key); }}
                          sx={{ height: 60, display: "flex", alignItems: "center", justifyContent: "center", cursor: "pointer", position: "relative", "&:hover": { borderColor: "primary.main" } }}
                        >
                          <InfoOutlinedIcon sx={{ position: "absolute", top: 4, right: 4, fontSize: 13, color: "text.disabled" }} />
                          <CardContent sx={{ p: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", "&:last-child": { pb: 1 } }}>
                            <Typography color="textSecondary">{t(card.key)}</Typography>
                            <Typography textAlign="center" variant="h6">{card.value}</Typography>
                          </CardContent>
                        </Card>
                      </Grid>
                    ))}
                  </Grid>
                  <Popover
                    open={Boolean(kpiPopoverAnchor)}
                    anchorEl={kpiPopoverAnchor}
                    onClose={() => { setKpiPopoverAnchor(null); setKpiPopoverKey(null); }}
                    anchorOrigin={{ vertical: "bottom", horizontal: "center" }}
                    transformOrigin={{ vertical: "top", horizontal: "center" }}
                    slotProps={{ paper: { sx: { maxWidth: 340, p: 0 } } }}
                  >
                    <Box sx={{ p: 2 }}>
                      <Typography variant="subtitle2" fontWeight={600} gutterBottom>
                        {kpiPopoverKey ? t(kpiPopoverKey) : ""}
                      </Typography>
                      <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: "pre-line" }}>
                        {kpiPopoverKey ? t(`${kpiPopoverKey}_desc`) : ""}
                      </Typography>
                    </Box>
                  </Popover>
                  {selectedCaseId && caseEvents.length > 0 ? (
                    <CaseTimeline events={caseEvents} />
                  ) : graphSvg ? (
                    <ProcessGraphSvg
                      svg={graphSvg}
                      graphMeta={graphMeta}
                      perspectiveId={filters.perspective}
                      caseIdLabel={caseIdLabel}
                      startDate={filters.startDate}
                      endDate={filters.endDate}
                      onPickCase={(cid) => setSelectedCaseId(cid)}
                    />
                  ) : images && images.length > 0 ? (
                    <GraphCarousel images={images} />
                  ) : graphError ? (
                    <Box sx={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center", p: 2 }}>
                      <Typography variant="body2" color="error" align="center">
                        {graphError}
                      </Typography>
                    </Box>
                  ) : (
                    <Box sx={{ flex: 1, display: "flex", justifyContent: "center", alignItems: "center" }}>
                      <Typography variant="body1" color="textSecondary">
                        {t("noGraph")}
                      </Typography>
                    </Box>
                  )}
                </Box>
              )}
              {graphTab === 2 && (
                <Box sx={{ flex: 1, minHeight: 0, p: 1 }}>
                  <Suspense fallback={<Box sx={{ display: "flex", justifyContent: "center", p: 2 }}><CircularProgress size={24} /></Box>}>
                    <ERDiagramTab partnerType={filters.partnerType} />
                  </Suspense>
                </Box>
              )}
              {graphTab === 1 && (
                <Box sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
                  <Suspense fallback={<Box sx={{ display: "flex", justifyContent: "center", p: 2 }}><CircularProgress size={24} /></Box>}>
                    <BIDashboardTab
                      biSubTab={biSubTab}
                      setBiSubTab={setBiSubTab}
                      biFilters={biFilters}
                      updateBiFilter={updateBiFilter}
                      onOptionsReady={handleBiOptionsReady}
                      partnerType={filters.partnerType}
                    />
                  </Suspense>
                </Box>
              )}
            </Box>
          </Paper>
    
          {/* Draggable divider */}
          <Box
            onMouseDown={handleSplitMouseDown}
            sx={{
              height: "8px",
              cursor: "ns-resize",
              backgroundColor: "transparent",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              flex: "0 0 auto",
              my: 0.5,
              "&:hover > div, &:active > div": { backgroundColor: "primary.main" },
            }}
          >
            <Box sx={{ width: "60px", height: "4px", borderRadius: 2, backgroundColor: "grey.400" }} />
          </Box>
          {/* Analytics Footer (LLM Insights)  {analytics && <AnalyticsTables analytics={analytics} />} */}
          <Paper sx={{ p: 3, flex: 1 - splitRatio, minHeight: 0, display: "flex", flexDirection: "column", overflow: "auto"}}>
            <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", mb: 1 }}>
              <Typography variant="h6" fontWeight="bold">
                {t("aiInsights")}
              </Typography>
              <ToggleButtonGroup
                size="small"
                exclusive
                value={reportMode}
                onChange={(_, v) => v && setReportMode(v)}
                aria-label={t("aiInsights")}
              >
                <ToggleButton value="simple" sx={{ textTransform: "none", px: 1.5 }}>{t("simpleMode")}</ToggleButton>
                <ToggleButton value="detailed" sx={{ textTransform: "none", px: 1.5 }}>{t("detailedMode")}</ToggleButton>
              </ToggleButtonGroup>
            </Box>
            <Divider sx={{ mb: 2 }} />
            <Typography
            variant="body1"
            component="div"
            sx={{
              lineHeight: 1.65,
              color: 'text.primary',
              '& > *:first-of-type': { mt: 0 },
              '& > *:last-child': { mb: 0 },
              '& p': { my: 1.25 },
              '& h1': { fontSize: '1.6rem', fontWeight: 600, mt: 2.5, mb: 1.25, letterSpacing: '-0.01em' },
              '& h2': { fontSize: '1.3rem', fontWeight: 600, mt: 2.25, mb: 1, letterSpacing: '-0.01em' },
              '& h3': { fontSize: '1.1rem', fontWeight: 600, mt: 2, mb: 0.75 },
              '& h4': { fontSize: '1rem', fontWeight: 600, mt: 1.5, mb: 0.5 },
              '& h5, & h6': { fontSize: '0.95rem', fontWeight: 600, mt: 1.25, mb: 0.5 },
              '& strong': { fontWeight: 600 },
              '& em': { fontStyle: 'italic' },
              '& ul, & ol': { pl: 3, my: 1 },
              '& li': { my: 0.35 },
              '& li > p': { my: 0.25 },
              '& hr': {
                border: 'none',
                borderTop: '1px solid',
                borderColor: 'divider',
                my: 2,
              },
              '& blockquote': {
                borderLeft: '3px solid',
                borderColor: 'primary.light',
                color: 'text.secondary',
                pl: 2,
                ml: 0,
                my: 1.5,
                fontStyle: 'italic',
              },
              '& a': { color: 'primary.main', textDecoration: 'none', '&:hover': { textDecoration: 'underline' } },
              '& code': {
                backgroundColor: 'grey.100',
                padding: '2px 6px',
                borderRadius: 1,
                fontFamily: 'monospace',
                fontSize: '0.85em',
              },
              '& pre': {
                backgroundColor: 'grey.100',
                padding: 1.5,
                borderRadius: 1,
                overflowX: 'auto',
                fontFamily: 'monospace',
                fontSize: '0.85em',
                my: 1.5,
              },
              '& pre code': { backgroundColor: 'transparent', padding: 0 },
              '& table': { borderCollapse: 'collapse', my: 1.5, width: '100%' },
              '& th, & td': { border: '1px solid', borderColor: 'divider', px: 1, py: 0.5, textAlign: 'left' },
              '& th': { backgroundColor: 'grey.50', fontWeight: 600 },
            }}
            dangerouslySetInnerHTML={{
              __html: llmInsights
                ? markdownToHtml(llmInsights)
                : `<p style="color:#6b7280;font-style:italic">${
                    loading || reportLoading
                      ? t("loadingInsights")
                      : t("startHint")
                  }</p>`,
            }}
            />



          </Paper>
          </Box>
        </Box>

        {/* Draggable vertical divider */}
        <Box
          onMouseDown={handleHorizSplitMouseDown}
          sx={{
            width: "8px",
            cursor: "ew-resize",
            backgroundColor: "transparent",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            flex: "0 0 auto",
            mx: 0.5,
            "&:hover > div, &:active > div": { backgroundColor: "primary.main" },
          }}
        >
          <Box sx={{ width: "4px", height: "60px", borderRadius: 2, backgroundColor: "grey.400" }} />
        </Box>

        {/* Right Section — resizable (Chatbot) */}
        <Box
          sx={{
            flex: 1 - horizSplitRatio,
            minWidth: 0,
            display: "flex",
            flexDirection: "column",
          }}
        >
          <Suspense fallback={<Box sx={{ display: "flex", justifyContent: "center", p: 2 }}><CircularProgress size={24} /></Box>}>
            <ChatbotBox filters={filters} />
          </Suspense>
        </Box>
      

      </Box>
    </Container>
  );
};

export default ProcessMiningDashboard;
