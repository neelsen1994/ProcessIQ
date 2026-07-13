import React, { Suspense, lazy } from "react";
import { Alert, Box, CircularProgress, Tab, Tabs } from "@mui/material";
import { useLanguage } from "../i18n/LanguageContext";

const BIFinanceTab   = lazy(() => import("./bi/BIFinanceTab"));
const BIClientsTab   = lazy(() => import("./bi/BIClientsTab"));
const BICoworkersTab = lazy(() => import("./bi/BICoworkersTab"));
const BIMaterialTab  = lazy(() => import("./bi/BIMaterialTab"));
const BISalesTab     = lazy(() => import("./bi/BISalesTab"));

const BICBFinanceTab   = lazy(() => import("./bi/client_b/BICBFinanceTab"));
const BICBClientsTab   = lazy(() => import("./bi/client_b/BICBClientsTab"));
const BICBCoworkersTab = lazy(() => import("./bi/client_b/BICBCoworkersTab"));
const BICBMaterialsTab = lazy(() => import("./bi/client_b/BICBMaterialsTab"));

const BICCFinanceTab = lazy(() => import("./bi/client_c/BICCFinanceTab"));

const KS_TAB_LABELS = [
  "Finance & Liquidity",
  "Clients & Projects",
  "Coworkers",
  "Material",
  "Sales",
];

const CLIENT_B_TAB_LABELS = [
  "Finance & Liquidity",
  "Clients & Projects",
  "Coworkers & Resources",
  "Materials",
];

const CLIENT_C_TAB_LABELS = [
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
      Ahrenfeld Bauservice <strong>{label}</strong> tab — implementation pending. Parity for this tab is on the roadmap.
    </Alert>
  </Box>
);

const BIDashboardTab = ({ biSubTab, setBiSubTab, biFilters, updateBiFilter, onOptionsReady, partnerType }) => {
  const { t } = useLanguage();
  const isClientB = partnerType === "client_b";
  const isClientC   = partnerType === "client_c";
  const tabLabels = isClientB ? CLIENT_B_TAB_LABELS
    : isClientC ? CLIENT_C_TAB_LABELS
    : KS_TAB_LABELS;

  const passProps = (tabKey) => ({
    filters:        biFilters[tabKey],
    onOptionsReady: (opts) => onOptionsReady(tabKey, opts),
  });

  const renderClientA = () => (
    <>
      {biSubTab === 0 && <BIFinanceTab   {...passProps("finance")} />}
      {biSubTab === 1 && <BIClientsTab   {...passProps("clients")} />}
      {biSubTab === 2 && <BICoworkersTab {...passProps("coworkers")} />}
      {biSubTab === 3 && <BIMaterialTab  {...passProps("material")} />}
      {biSubTab === 4 && <BISalesTab     {...passProps("sales")} />}
    </>
  );

  const renderClientB = () => (
    <>
      {biSubTab === 0 && <BICBFinanceTab   {...passProps("gFinance")} />}
      {biSubTab === 1 && <BICBClientsTab   {...passProps("gClients")} />}
      {biSubTab === 2 && <BICBCoworkersTab {...passProps("gCoworkers")} />}
      {biSubTab === 3 && <BICBMaterialsTab {...passProps("gMaterials")} />}
    </>
  );

  const renderClientC = () => (
    <>
      {biSubTab === 0 && <BICCFinanceTab {...passProps("bBFinance")} />}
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
          {isClientB ? renderClientB()
            : isClientC ? renderClientC()
            : renderClientA()}
        </Suspense>
      </Box>
    </Box>
  );
};

export default BIDashboardTab;
