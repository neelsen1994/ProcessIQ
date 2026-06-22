import React from "react";
import {
  Accordion, AccordionSummary, AccordionDetails,
  Autocomplete, Box, Checkbox, Chip, FormControlLabel, MenuItem, Slider,
  TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { useLanguage } from "../i18n/LanguageContext";
import { SIZE_ORDER, SIZE_LABEL, CUR_YEAR } from "./bi/biUtils";

const MONTH_LABELS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

const SectionLabel = ({ text }) => (
  <Typography variant="caption" color="textSecondary" sx={{ display: "block", mt: 1.5, mb: 0.5, fontWeight: 600 }}>
    {text}
  </Typography>
);

const YearRangeSlider = ({ value, onChange, min, max }) => {
  const { t } = useLanguage();
  return (
    <>
      <SectionLabel text={t("biYearRange")} />
      <Slider
        value={value}
        onChange={(_, v) => onChange(v)}
        min={min || 2010}
        max={max || CUR_YEAR}
        marks
        valueLabelDisplay="auto"
        size="small"
        sx={{ mt: 1 }}
      />
    </>
  );
};

// ── Finance filters ────────────────────────────────────────────────────────────
const FinanceFilters = ({ filters, update, options }) => {
  const { t } = useLanguage();
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />
      <SectionLabel text={t("biQuarters")} />
      <ToggleButtonGroup
        size="small"
        value={filters.quarters}
        onChange={(_, v) => v.length > 0 && update({ quarters: v })}
        sx={{ flexWrap: "wrap", gap: 0.5, mt: 0.5 }}
      >
        {[1, 2, 3, 4].map((q) => (
          <ToggleButton key={q} value={q} sx={{ px: 1.5, py: 0.25, minWidth: 0 }}>Q{q}</ToggleButton>
        ))}
      </ToggleButtonGroup>

      {options?.statuses?.length > 0 && (
        <>
          <SectionLabel text={t("biInvStatuses")} />
          <Autocomplete
            multiple
            size="small"
            options={options.statuses}
            value={filters.statuses}
            onChange={(_, v) => update({ statuses: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder={t("biInvStatuses")} />}
          />
        </>
      )}

      {options?.costCenters?.length > 0 && (
        <>
          <SectionLabel text={t("biCostCenters")} />
          <Autocomplete
            multiple
            size="small"
            options={options.costCenters}
            value={filters.costCenters}
            onChange={(_, v) => update({ costCenters: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder={t("biCostCenters")} />}
          />
        </>
      )}

      <SectionLabel text="Include sources" />
      <ToggleButtonGroup
        size="small"
        value={filters.ccSources || ["Salaries", "Liabilities"]}
        onChange={(_, v) => v.length > 0 && update({ ccSources: v })}
        sx={{ flexWrap: "wrap", gap: 0.5, mt: 0.5 }}
      >
        <ToggleButton value="Salaries"    sx={{ px: 1.5, py: 0.25, fontSize: "0.72rem", minWidth: 0 }}>Salaries</ToggleButton>
        <ToggleButton value="Liabilities" sx={{ px: 1.5, py: 0.25, fontSize: "0.72rem", minWidth: 0 }}>Liabilities</ToggleButton>
      </ToggleButtonGroup>
    </>
  );
};

// ── Clients filters ────────────────────────────────────────────────────────────
const ClientsFilters = ({ filters, update, options }) => {
  const { t } = useLanguage();
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      <SectionLabel text={t("biCustType")} />
      <TextField
        select size="small" fullWidth
        value={filters.custType}
        onChange={(e) => update({ custType: e.target.value })}
      >
        <MenuItem value="all">{t("biCustAll")}</MenuItem>
        <MenuItem value="recurring">{t("biCustRecurring")}</MenuItem>
        <MenuItem value="new">{t("biCustNew")}</MenuItem>
      </TextField>

      {options?.countries?.length > 0 && (
        <>
          <SectionLabel text={t("biCountries")} />
          <Autocomplete
            multiple size="small"
            options={options.countries}
            value={filters.countries}
            onChange={(_, v) => update({ countries: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder={t("biCountries")} />}
          />
        </>
      )}

      <SectionLabel text={t("biProjectSizes")} />
      <ToggleButtonGroup
        size="small"
        value={filters.sizes}
        onChange={(_, v) => v.length > 0 && update({ sizes: v })}
        sx={{ flexWrap: "wrap", gap: 0.5, mt: 0.5 }}
      >
        {SIZE_ORDER.map((sz) => (
          <ToggleButton key={sz} value={sz} sx={{ px: 1, py: 0.25, fontSize: "0.7rem", minWidth: 0 }}>
            {SIZE_LABEL[sz].replace(" ", " ")}
          </ToggleButton>
        ))}
      </ToggleButtonGroup>

      <SectionLabel text={t("biMinProjects")} />
      <TextField
        type="number" size="small" fullWidth
        value={filters.minProjects}
        onChange={(e) => update({ minProjects: Math.max(1, +e.target.value) })}
        inputProps={{ min: 1 }}
      />

      <SectionLabel text={t("biMinValue")} />
      <TextField
        type="number" size="small" fullWidth
        value={filters.minValue}
        onChange={(e) => update({ minValue: Math.max(0, +e.target.value) })}
        inputProps={{ min: 0, step: 1000 }}
      />
    </>
  );
};

// ── Coworkers filters ──────────────────────────────────────────────────────────
const CoworkersFilters = ({ filters, update, options }) => {
  const { t } = useLanguage();
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      {options?.teamNames?.length > 0 && (
        <>
          <SectionLabel text={t("biTeamsList")} />
          <Autocomplete
            multiple size="small"
            options={options.teamNames}
            value={filters.teamNames}
            onChange={(_, v) => update({ teamNames: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder={t("biTeamsList")} />}
          />
        </>
      )}

      <SectionLabel text={t("biMonths")} />
      <Autocomplete
        multiple size="small"
        options={[1,2,3,4,5,6,7,8,9,10,11,12]}
        getOptionLabel={(m) => MONTH_LABELS[m - 1]}
        value={filters.months}
        onChange={(_, v) => update({ months: v })}
        renderTags={(val, getProps) =>
          val.map((opt, idx) => (
            <Chip key={opt} label={MONTH_LABELS[opt - 1]} size="small" {...getProps({ index: idx })} />
          ))
        }
        renderInput={(params) => <TextField {...params} placeholder={t("biMonths")} />}
      />

      {options?.statuses?.length > 0 && (
        <>
          <SectionLabel text="Status" />
          <Autocomplete
            multiple size="small"
            options={options.statuses}
            value={filters.statuses}
            onChange={(_, v) => update({ statuses: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Status" />}
          />
        </>
      )}

      <SectionLabel text="📊 Diagrammoptionen" />
      <SectionLabel text="Diagrammtyp (Produktivität)" />
      <TextField select size="small" fullWidth value={filters.prodChartType || "Linie"}
        onChange={(e) => update({ prodChartType: e.target.value })}>
        <MenuItem value="Linie">Linie</MenuItem>
        <MenuItem value="Fläche">Fläche</MenuItem>
        <MenuItem value="Balken">Balken</MenuItem>
      </TextField>

      <SectionLabel text="Heatmap-Kennzahl" />
      <TextField select size="small" fullWidth value={filters.heatmapMetric || "performance"}
        onChange={(e) => update({ heatmapMetric: e.target.value })}>
        <MenuItem value="performance">Leistung (%)</MenuItem>
        <MenuItem value="abscence">Abwesenheit</MenuItem>
        <MenuItem value="sum_credit">Gutschrift</MenuItem>
        <MenuItem value="members_count">Teamgröße</MenuItem>
      </TextField>

      <SectionLabel text="Vergleichskennzahl" />
      <TextField select size="small" fullWidth value={filters.compMetric || "performance"}
        onChange={(e) => update({ compMetric: e.target.value })}>
        <MenuItem value="performance">Leistung</MenuItem>
        <MenuItem value="abscence">Abwesenheit</MenuItem>
        <MenuItem value="sum_credit">Gutschrift</MenuItem>
        <MenuItem value="sum_used_realtime">Echtzeit genutzt</MenuItem>
        <MenuItem value="members_count">Teamgröße</MenuItem>
      </TextField>

      <SectionLabel text="Aggregation (Vergleich)" />
      <TextField select size="small" fullWidth value={filters.compAgg || "Mittel"}
        onChange={(e) => update({ compAgg: e.target.value })}>
        <MenuItem value="Mittel">Mittel</MenuItem>
        <MenuItem value="Summe">Summe</MenuItem>
        <MenuItem value="Max">Max</MenuItem>
        <MenuItem value="Min">Min</MenuItem>
      </TextField>
    </>
  );
};

// ── Material filters ───────────────────────────────────────────────────────────
const MaterialFilters = ({ filters, update, options }) => {
  const { t } = useLanguage();
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      <SectionLabel text={t("biMinMaterial")} />
      <TextField
        type="number" size="small" fullWidth
        value={filters.minMaterial}
        onChange={(e) => update({ minMaterial: Math.max(0, +e.target.value) })}
        inputProps={{ min: 0, step: 1000 }}
      />

      <SectionLabel text={t("biTopNProjects")} />
      <Slider
        value={filters.topNProjects}
        onChange={(_, v) => update({ topNProjects: v })}
        min={5} max={50} marks valueLabelDisplay="auto" size="small" sx={{ mt: 1 }}
      />

      <SectionLabel text={t("biTopNSuppliers")} />
      <Slider
        value={filters.topNSuppliers}
        onChange={(_, v) => update({ topNSuppliers: v })}
        min={5} max={30} marks valueLabelDisplay="auto" size="small" sx={{ mt: 1 }}
      />

      <SectionLabel text={t("biProcAgg")} />
      <TextField select size="small" fullWidth value={filters.procAgg}
        onChange={(e) => update({ procAgg: e.target.value })}>
        <MenuItem value="By invoice month">Nach Rechnungsmonat</MenuItem>
        <MenuItem value="By invoice quarter">Nach Rechnungsquartal</MenuItem>
        <MenuItem value="By invoice year">Nach Rechnungsjahr</MenuItem>
      </TextField>

      <SectionLabel text="📊 Diagrammoptionen" />
      <SectionLabel text="Diagrammmodus (Projekte)" />
      <TextField select size="small" fullWidth value={filters.matChartMode || "Gestapelt"}
        onChange={(e) => update({ matChartMode: e.target.value })}>
        <MenuItem value="Gestapelt">Gestapelt (Material + Arbeit)</MenuItem>
        <MenuItem value="Nur Material">Nur Material</MenuItem>
      </TextField>

      <SectionLabel text="Sortierung (Projekte)" />
      <TextField select size="small" fullWidth value={filters.matSortBy || "Materialkosten"}
        onChange={(e) => update({ matSortBy: e.target.value })}>
        <MenuItem value="Materialkosten">Materialkosten</MenuItem>
        <MenuItem value="Umsatz">Umsatz</MenuItem>
        <MenuItem value="Materialanteil">Materialanteil (%)</MenuItem>
      </TextField>

      <SectionLabel text="Streudiagramm Y-Achse" />
      <TextField select size="small" fullWidth value={filters.scatterYAxis || "material_pct"}
        onChange={(e) => update({ scatterYAxis: e.target.value })}>
        <MenuItem value="material_pct">Materialanteil (%)</MenuItem>
        <MenuItem value="estimated_labor">Arbeitskosten (€)</MenuItem>
        <MenuItem value="total_revenue">Gesamtumsatz (€)</MenuItem>
      </TextField>

      <SectionLabel text="Beschaffungsmetrik" />
      <TextField select size="small" fullWidth value={filters.procMetric || "Gesamtbetrag"}
        onChange={(e) => update({ procMetric: e.target.value })}>
        <MenuItem value="Gesamtbetrag">Gesamtbetrag (€)</MenuItem>
        <MenuItem value="Anzahl Rechnungen">Anzahl Rechnungen</MenuItem>
      </TextField>

      <FormControlLabel sx={{ mt: 0.5 }}
        control={<Checkbox size="small" checked={filters.procShowRolling !== false}
          onChange={(e) => update({ procShowRolling: e.target.checked })} />}
        label={<Typography variant="caption">3-Perioden-Ø anzeigen</Typography>}
      />

      <SectionLabel text="Lieferantensortierung" />
      <TextField select size="small" fullWidth value={filters.supplierSortBy || "Gesamtrechnung"}
        onChange={(e) => update({ supplierSortBy: e.target.value })}>
        <MenuItem value="Gesamtrechnung">Gesamtrechnung</MenuItem>
        <MenuItem value="Anzahl Rechnungen">Anzahl Rechnungen</MenuItem>
        <MenuItem value="Ausstehend">Ausstehend</MenuItem>
      </TextField>

      <SectionLabel text="Lieferantendiagramm" />
      <TextField select size="small" fullWidth value={filters.supplierChartType || "Gestapelt"}
        onChange={(e) => update({ supplierChartType: e.target.value })}>
        <MenuItem value="Gestapelt">Gestapeltes Balkendiagramm</MenuItem>
        <MenuItem value="Treemap">Treemap</MenuItem>
      </TextField>
    </>
  );
};

// ── Sales filters ──────────────────────────────────────────────────────────────
const SalesFilters = ({ filters, update, options }) => {
  const { t } = useLanguage();
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      <SectionLabel text={t("biCustType")} />
      <TextField
        select size="small" fullWidth
        value={filters.custType}
        onChange={(e) => update({ custType: e.target.value })}
      >
        <MenuItem value="all">{t("biCustAll")}</MenuItem>
        <MenuItem value="recurring">{t("biCustRecurring")}</MenuItem>
        <MenuItem value="new">{t("biCustNew")}</MenuItem>
      </TextField>

      {options?.countries?.length > 0 && (
        <>
          <SectionLabel text={t("biCountries")} />
          <Autocomplete
            multiple size="small"
            options={options.countries}
            value={filters.countries}
            onChange={(_, v) => update({ countries: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder={t("biCountries")} />}
          />
        </>
      )}

      <SectionLabel text={t("biMinRevenue")} />
      <TextField
        type="number" size="small" fullWidth
        value={filters.minRevenue}
        onChange={(e) => update({ minRevenue: Math.max(0, +e.target.value) })}
        inputProps={{ min: 0, step: 500 }}
      />

      <SectionLabel text={t("biMinProjects")} />
      <TextField
        type="number" size="small" fullWidth
        value={filters.minProjects}
        onChange={(e) => update({ minProjects: Math.max(1, +e.target.value) })}
        inputProps={{ min: 1 }}
      />

      <SectionLabel text={t("biTopNClients")} />
      <Slider value={filters.topN} onChange={(_, v) => update({ topN: v })}
        min={5} max={30} marks valueLabelDisplay="auto" size="small" sx={{ mt: 1 }} />

      <SectionLabel text="📊 Diagrammoptionen" />
      <SectionLabel text="Sortierung Kunden" />
      <TextField select size="small" fullWidth value={filters.sortMetric || "Total Paid (€)"}
        onChange={(e) => update({ sortMetric: e.target.value })}>
        <MenuItem value="Total Paid (€)">Bezahlt (€)</MenuItem>
        <MenuItem value="Total Billed (€)">Abgerechnet (€)</MenuItem>
        <MenuItem value="Outstanding (€)">Ausstehend (€)</MenuItem>
        <MenuItem value="# Projects">Anzahl Projekte</MenuItem>
      </TextField>

      <SectionLabel text="Trendaggregation" />
      <TextField select size="small" fullWidth value={filters.trendAgg || "Summe"}
        onChange={(e) => update({ trendAgg: e.target.value })}>
        <MenuItem value="Summe">Summe</MenuItem>
        <MenuItem value="Mittel">Mittel</MenuItem>
        <MenuItem value="Anzahl">Anzahl</MenuItem>
      </TextField>

      <SectionLabel text="Trenddiagrammtyp" />
      <TextField select size="small" fullWidth value={filters.trendChartType || "Linie"}
        onChange={(e) => update({ trendChartType: e.target.value })}>
        <MenuItem value="Linie">Linie</MenuItem>
        <MenuItem value="Balken">Balken</MenuItem>
        <MenuItem value="Fläche">Fläche</MenuItem>
      </TextField>

      <SectionLabel text="Länderkennzahl" />
      <TextField select size="small" fullWidth value={filters.countryMetric || "paid"}
        onChange={(e) => update({ countryMetric: e.target.value })}>
        <MenuItem value="paid">Umsatz (€)</MenuItem>
        <MenuItem value="billed">Abgerechnet (€)</MenuItem>
        <MenuItem value="clients">Anzahl Kunden</MenuItem>
      </TextField>
    </>
  );
};

// ── Ahrenfeld Finance filters ──────────────────────────────────────────────────
const GFinanceFilters = ({ filters, update, options }) => {
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />
      <SectionLabel text="Quarters" />
      <ToggleButtonGroup
        size="small"
        value={filters.quarters}
        onChange={(_, v) => v.length > 0 && update({ quarters: v })}
        sx={{ flexWrap: "wrap", gap: 0.5, mt: 0.5 }}
      >
        {[1, 2, 3, 4].map((q) => (
          <ToggleButton key={q} value={q} sx={{ px: 1.5, py: 0.25, minWidth: 0 }}>Q{q}</ToggleButton>
        ))}
      </ToggleButtonGroup>

      {options?.statuses?.length > 0 && (
        <>
          <SectionLabel text="Invoice Statuses" />
          <Autocomplete
            multiple size="small"
            options={options.statuses}
            value={filters.statuses}
            onChange={(_, v) => update({ statuses: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Invoice Statuses" />}
          />
        </>
      )}

      <FormControlLabel
        sx={{ mt: 1 }}
        control={
          <Checkbox
            size="small"
            checked={!!filters.showCumulative}
            onChange={(e) => update({ showCumulative: e.target.checked })}
          />
        }
        label={<Typography variant="caption">Show cumulative outstanding</Typography>}
      />
    </>
  );
};

// ── Ahrenfeld Clients filters ──────────────────────────────────────────────────
const GClientsFilters = ({ filters, update, options }) => {
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      {options?.countries?.length > 0 && (
        <>
          <SectionLabel text="Countries" />
          <Autocomplete
            multiple size="small"
            options={options.countries}
            value={filters.countries}
            onChange={(_, v) => update({ countries: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Countries" />}
          />
        </>
      )}

      {options?.orderStatuses?.length > 0 && (
        <>
          <SectionLabel text="Order Status" />
          <Autocomplete
            multiple size="small"
            options={options.orderStatuses}
            value={filters.orderStatuses}
            onChange={(_, v) => update({ orderStatuses: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Order Status" />}
          />
        </>
      )}

      {options?.projectStatuses?.length > 0 && (
        <>
          <SectionLabel text="Project Status" />
          <Autocomplete
            multiple size="small"
            options={options.projectStatuses}
            value={filters.projectStatuses}
            onChange={(_, v) => update({ projectStatuses: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Project Status" />}
          />
        </>
      )}

      <SectionLabel text="Top N clients" />
      <Slider
        value={filters.topN || 20}
        onChange={(_, v) => update({ topN: v })}
        min={10} max={50} step={5} marks valueLabelDisplay="auto" size="small" sx={{ mt: 1 }}
      />
    </>
  );
};

// ── Ahrenfeld Coworkers filters ────────────────────────────────────────────────
const GCoworkersFilters = ({ filters, update, options }) => {
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      {options?.costCenters?.length > 0 && (
        <>
          <SectionLabel text="Cost Centers" />
          <Autocomplete
            multiple size="small"
            options={options.costCenters}
            value={filters.costCenters}
            onChange={(_, v) => update({ costCenters: v })}
            getOptionLabel={(opt) => String(opt)}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={String(opt)} label={String(opt)} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Cost Centers" />}
          />
        </>
      )}
    </>
  );
};

// ── Ahrenfeld Materials filters ────────────────────────────────────────────────
const GMaterialsFilters = ({ filters, update, options }) => {
  return (
    <>
      <YearRangeSlider
        value={filters.yearRange}
        onChange={(v) => update({ yearRange: v })}
        min={options?.yearMin}
        max={options?.yearMax}
      />

      {options?.materialTypes?.length > 0 && (
        <>
          <SectionLabel text="Material Types" />
          <Autocomplete
            multiple size="small"
            options={options.materialTypes}
            value={filters.materialTypes}
            onChange={(_, v) => update({ materialTypes: v })}
            renderTags={(val, getProps) =>
              val.map((opt, idx) => <Chip key={opt} label={opt} size="small" {...getProps({ index: idx })} />)
            }
            renderInput={(params) => <TextField {...params} placeholder="Material Types" />}
          />
        </>
      )}

      <SectionLabel text="Top N materials" />
      <Slider
        value={filters.topN || 20}
        onChange={(_, v) => update({ topN: v })}
        min={10} max={50} step={5} marks valueLabelDisplay="auto" size="small" sx={{ mt: 1 }}
      />
    </>
  );
};

// ── Main Panel ─────────────────────────────────────────────────────────────────
const KS_TAB_KEYS        = ["finance", "clients", "coworkers", "material", "sales"];
const Ahrenfeld_TAB_KEYS = ["gFinance", "gClients", "gCoworkers", "gMaterials"];
const Falkner_TAB_KEYS   = ["bBFinance"];

const BIFilterPanel = ({ biSubTab, biFilters, updateBiFilter, biOptions, partnerType }) => {
  const { t } = useLanguage();
  const isAhrenfeld = partnerType === "Ahrenfeld";
  const isFalkner   = partnerType === "Falkner";
  const tabKeys = isAhrenfeld ? Ahrenfeld_TAB_KEYS
    : isFalkner ? Falkner_TAB_KEYS
    : KS_TAB_KEYS;

  const tabKey  = tabKeys[biSubTab] || tabKeys[0];
  const update  = (patch) => updateBiFilter(tabKey, patch);
  const filters = biFilters[tabKey] || {};
  const options = biOptions[tabKey] || {};

  return (
    <Accordion disableGutters elevation={0} defaultExpanded sx={{ mt: 1, "&:before": { display: "none" } }}>
      <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0 }}>
        <Typography variant="subtitle2">BI {t("filters")}</Typography>
      </AccordionSummary>
      <AccordionDetails sx={{ px: 0, pt: 0 }}>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
          {!isAhrenfeld && !isFalkner && biSubTab === 0 && <FinanceFilters   filters={filters} update={update} options={options} />}
          {!isAhrenfeld && !isFalkner && biSubTab === 1 && <ClientsFilters   filters={filters} update={update} options={options} />}
          {!isAhrenfeld && !isFalkner && biSubTab === 2 && <CoworkersFilters filters={filters} update={update} options={options} />}
          {!isAhrenfeld && !isFalkner && biSubTab === 3 && <MaterialFilters  filters={filters} update={update} options={options} />}
          {!isAhrenfeld && !isFalkner && biSubTab === 4 && <SalesFilters     filters={filters} update={update} options={options} />}

          {isAhrenfeld && biSubTab === 0 && <GFinanceFilters   filters={filters} update={update} options={options} />}
          {isAhrenfeld && biSubTab === 1 && <GClientsFilters   filters={filters} update={update} options={options} />}
          {isAhrenfeld && biSubTab === 2 && <GCoworkersFilters filters={filters} update={update} options={options} />}
          {isAhrenfeld && biSubTab === 3 && <GMaterialsFilters filters={filters} update={update} options={options} />}

          {isFalkner && biSubTab === 0 && <GFinanceFilters filters={filters} update={update} options={options} />}
        </Box>
      </AccordionDetails>
    </Accordion>
  );
};

export default BIFilterPanel;
