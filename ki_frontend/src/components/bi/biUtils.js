export const PLOT_CONFIG = { displaylogo: false, responsive: true };

export const LAYOUT_BASE = {
  autosize: true,
  margin: { l: 50, r: 20, t: 40, b: 60 },
  paper_bgcolor: "rgba(0,0,0,0)",
  plot_bgcolor: "rgba(0,0,0,0)",
  font: { size: 11 },
};

export const SIZE_ORDER = ["VERY_SMALL", "SMALL", "AVERAGE", "BIG", "VERY_BIG"];
export const SIZE_LABEL = {
  VERY_SMALL: "Very Small", SMALL: "Small", AVERAGE: "Average",
  BIG: "Big", VERY_BIG: "Very Big",
};
export const SIZE_COLORS = {
  "Very Small": "#b2dfdb", "Small": "#4db6ac", "Average": "#009688",
  "Big": "#00796b", "Very Big": "#004d40",
};

export const COUNTRY_ISO3 = {
  deutschland: "DEU", österreich: "AUT", schweiz: "CHE", frankreich: "FRA",
  niederlande: "NLD", belgien: "BEL", italien: "ITA", spanien: "ESP",
  großbritannien: "GBR", schweden: "SWE", dänemark: "DNK", norwegen: "NOR",
  finnland: "FIN", luxemburg: "LUX", ungarn: "HUN", irland: "IRL",
  portugal: "PRT", liechtenstein: "LIE", polen: "POL",
  germany: "DEU", austria: "AUT", switzerland: "CHE", france: "FRA",
  netherlands: "NLD", belgium: "BEL", italy: "ITA", spain: "ESP",
  "united kingdom": "GBR", sweden: "SWE", denmark: "DNK", norway: "NOR",
  finland: "FIN", luxembourg: "LUX", hungary: "HUN", ireland: "IRL",
  poland: "POL",
};

export const toIso3 = (name) => {
  if (!name) return null;
  const v = String(name).trim();
  if (v.length === 3 && v === v.toUpperCase()) return v;
  return COUNTRY_ISO3[v.toLowerCase()] || null;
};

export const fmtEur = (n) =>
  `€ ${(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;

export const CUR_YEAR = new Date().getFullYear();

export const KPI_CARD_SX = {
  height: 72,
  borderColor: "primary.light",
};

export const KPI_CONTENT_SX = {
  p: 1,
  display: "flex",
  flexDirection: "column",
  alignItems: "center",
  justifyContent: "center",
  "&:last-child": { pb: 1 },
};
