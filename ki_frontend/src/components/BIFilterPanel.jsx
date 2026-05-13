import React from "react";
import {
  Accordion, AccordionSummary, AccordionDetails,
  Autocomplete, Box, Chip, MenuItem, Slider,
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
      <TextField
        select size="small" fullWidth
        value={filters.procAgg}
        onChange={(e) => update({ procAgg: e.target.value })}
      >
        <MenuItem value="Monthly">{t("biProcMonthly") || "Monthly"}</MenuItem>
        <MenuItem value="Quarterly">{t("biProcQuarterly") || "Quarterly"}</MenuItem>
        <MenuItem value="Yearly">{t("biProcYearly") || "Yearly"}</MenuItem>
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
      <Slider
        value={filters.topN}
        onChange={(_, v) => update({ topN: v })}
        min={5} max={30} marks valueLabelDisplay="auto" size="small" sx={{ mt: 1 }}
      />
    </>
  );
};

// ── Main Panel ─────────────────────────────────────────────────────────────────
const BIFilterPanel = ({ biSubTab, biFilters, updateBiFilter, biOptions }) => {
  const { t } = useLanguage();

  const tabKey = ["finance", "clients", "coworkers", "material", "sales"][biSubTab] || "finance";
  const update = (patch) => updateBiFilter(tabKey, patch);
  const filters = biFilters[tabKey] || {};
  const options = biOptions[tabKey] || {};

  return (
    <Accordion disableGutters elevation={0} defaultExpanded sx={{ mt: 1, "&:before": { display: "none" } }}>
      <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0 }}>
        <Typography variant="subtitle2">BI {t("filters")}</Typography>
      </AccordionSummary>
      <AccordionDetails sx={{ px: 0, pt: 0 }}>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
          {biSubTab === 0 && <FinanceFilters   filters={filters} update={update} options={options} />}
          {biSubTab === 1 && <ClientsFilters   filters={filters} update={update} options={options} />}
          {biSubTab === 2 && <CoworkersFilters filters={filters} update={update} options={options} />}
          {biSubTab === 3 && <MaterialFilters  filters={filters} update={update} options={options} />}
          {biSubTab === 4 && <SalesFilters     filters={filters} update={update} options={options} />}
        </Box>
      </AccordionDetails>
    </Accordion>
  );
};

export default BIFilterPanel;
