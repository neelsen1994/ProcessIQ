import axios from "axios";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://141.79.232.130:7000";

export const BI_SERVICE_URL =
  import.meta.env.VITE_BI_SERVICE_URL || "http://141.79.232.130:8003";

export const BI_Ahrenfeld_URL =
  import.meta.env.VITE_BI_Ahrenfeld_URL || "http://141.79.232.130:8005";

export const BI_Falkner_URL =
  import.meta.env.VITE_BI_Falkner_URL || "http://141.79.232.130:8007";

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: { "Content-Type": "application/json" },
});

export const biServiceApi = axios.create({
  baseURL: BI_SERVICE_URL,
  headers: { "Content-Type": "application/json" },
});

export const biAhrenfeldApi = axios.create({
  baseURL: BI_Ahrenfeld_URL,
  headers: { "Content-Type": "application/json" },
});

export const biFalknerApi = axios.create({
  baseURL: BI_Falkner_URL,
  headers: { "Content-Type": "application/json" },
});
