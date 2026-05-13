import React, { Suspense, lazy } from "react";
import { Box, CircularProgress, Tab, Tabs } from "@mui/material";
import { useLanguage } from "../i18n/LanguageContext";

const BIFinanceTab   = lazy(() => import("./bi/BIFinanceTab"));
const BIClientsTab   = lazy(() => import("./bi/BIClientsTab"));
const BICoworkersTab = lazy(() => import("./bi/BICoworkersTab"));
const BIMaterialTab  = lazy(() => import("./bi/BIMaterialTab"));
const BISalesTab     = lazy(() => import("./bi/BISalesTab"));

const TAB_LABELS = [
  "Finance & Liquidity",
  "Clients & Projects",
  "Coworkers",
  "Material",
  "Sales",
];

const Loader = () => (
  <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
    <CircularProgress size={28} />
  </Box>
);

const BIDashboardTab = ({ biSubTab, setBiSubTab, biFilters, updateBiFilter, onOptionsReady }) => {
  const { t } = useLanguage();

  const passProps = (tabKey) => ({
    filters:        biFilters[tabKey],
    onOptionsReady: (opts) => onOptionsReady(tabKey, opts),
  });

  return (
    <Box sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
      <Tabs
        value={biSubTab}
        onChange={(_, v) => setBiSubTab(v)}
        variant="scrollable"
        scrollButtons="auto"
        sx={{ borderBottom: 1, borderColor: "divider", minHeight: 40, flexShrink: 0 }}
      >
        {TAB_LABELS.map((label, i) => (
          <Tab key={i} label={label} sx={{ minHeight: 40, py: 0.5, textTransform: "none", fontSize: "0.8rem" }} />
        ))}
      </Tabs>

      <Box sx={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
        <Suspense fallback={<Loader />}>
          {biSubTab === 0 && <BIFinanceTab   {...passProps("finance")} />}
          {biSubTab === 1 && <BIClientsTab   {...passProps("clients")} />}
          {biSubTab === 2 && <BICoworkersTab {...passProps("coworkers")} />}
          {biSubTab === 3 && <BIMaterialTab  {...passProps("material")} />}
          {biSubTab === 4 && <BISalesTab     {...passProps("sales")} />}
        </Suspense>
      </Box>
    </Box>
  );
};

export default BIDashboardTab;
