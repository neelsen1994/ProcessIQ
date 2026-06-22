import React, { Suspense, lazy } from "react";
import { Alert, Box, CircularProgress, Tab, Tabs } from "@mui/material";
import { useLanguage } from "../i18n/LanguageContext";

const BIFinanceTab   = lazy(() => import("./bi/BIFinanceTab"));
const BIClientsTab   = lazy(() => import("./bi/BIClientsTab"));
const BICoworkersTab = lazy(() => import("./bi/BICoworkersTab"));
const BIMaterialTab  = lazy(() => import("./bi/BIMaterialTab"));
const BISalesTab     = lazy(() => import("./bi/BISalesTab"));

const BIGFinanceTab   = lazy(() => import("./bi/Ahrenfeld/BIGFinanceTab"));
const BIGClientsTab   = lazy(() => import("./bi/Ahrenfeld/BIGClientsTab"));
const BIGCoworkersTab = lazy(() => import("./bi/Ahrenfeld/BIGCoworkersTab"));
const BIGMaterialsTab = lazy(() => import("./bi/Ahrenfeld/BIGMaterialsTab"));

const BIBFinanceTab = lazy(() => import("./bi/Falkner/BIBFinanceTab"));

const KS_TAB_LABELS = [
  "Finance & Liquidity",
  "Clients & Projects",
  "Coworkers",
  "Material",
  "Sales",
];

const Ahrenfeld_TAB_LABELS = [
  "Finance & Liquidity",
  "Clients & Projects",
  "Coworkers & Resources",
  "Materials",
];

const Falkner_TAB_LABELS = [
  "Daten Visualisierung",
];

const Loader = () => (
  <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
    <CircularProgress size={28} />
  </Box>
);

const ComingSoon = ({ label }) => (
  <Box sx={{ p: 2 }}>
    <Alert severity="info">
      Ahrenfeld <strong>{label}</strong> tab — implementation pending. Parity for this tab is on the roadmap.
    </Alert>
  </Box>
);

const BIDashboardTab = ({ biSubTab, setBiSubTab, biFilters, updateBiFilter, onOptionsReady, partnerType }) => {
  const { t } = useLanguage();
  const isAhrenfeld = partnerType === "Ahrenfeld";
  const isFalkner   = partnerType === "Falkner";
  const tabLabels = isAhrenfeld ? Ahrenfeld_TAB_LABELS
    : isFalkner ? Falkner_TAB_LABELS
    : KS_TAB_LABELS;

  const passProps = (tabKey) => ({
    filters:        biFilters[tabKey],
    onOptionsReady: (opts) => onOptionsReady(tabKey, opts),
  });

  const renderReiterVogt = () => (
    <>
      {biSubTab === 0 && <BIFinanceTab   {...passProps("finance")} />}
      {biSubTab === 1 && <BIClientsTab   {...passProps("clients")} />}
      {biSubTab === 2 && <BICoworkersTab {...passProps("coworkers")} />}
      {biSubTab === 3 && <BIMaterialTab  {...passProps("material")} />}
      {biSubTab === 4 && <BISalesTab     {...passProps("sales")} />}
    </>
  );

  const renderAhrenfeld = () => (
    <>
      {biSubTab === 0 && <BIGFinanceTab   {...passProps("gFinance")} />}
      {biSubTab === 1 && <BIGClientsTab   {...passProps("gClients")} />}
      {biSubTab === 2 && <BIGCoworkersTab {...passProps("gCoworkers")} />}
      {biSubTab === 3 && <BIGMaterialsTab {...passProps("gMaterials")} />}
    </>
  );

  const renderFalkner = () => (
    <>
      {biSubTab === 0 && <BIBFinanceTab {...passProps("bBFinance")} />}
    </>
  );

  return (
    <Box sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
      <Tabs
        value={biSubTab}
        onChange={(_, v) => setBiSubTab(v)}
        variant="scrollable"
        scrollButtons="auto"
        sx={{ borderBottom: 1, borderColor: "divider", minHeight: 40, flexShrink: 0 }}
      >
        {tabLabels.map((label, i) => (
          <Tab key={i} label={label} sx={{ minHeight: 40, py: 0.5, textTransform: "none", fontSize: "0.8rem" }} />
        ))}
      </Tabs>

      <Box sx={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
        <Suspense fallback={<Loader />}>
          {isAhrenfeld ? renderAhrenfeld()
            : isFalkner ? renderFalkner()
            : renderReiterVogt()}
        </Suspense>
      </Box>
    </Box>
  );
};

export default BIDashboardTab;
