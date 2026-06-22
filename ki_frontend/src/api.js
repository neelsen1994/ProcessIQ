import axios from "axios";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://141.79.232.130:7000";

export const BI_SERVICE_URL =
  import.meta.env.VITE_BI_SERVICE_URL || "http://141.79.232.130:8003";

export const BI_GOTTSBERG_URL =
  import.meta.env.VITE_BI_GOTTSBERG_URL || "http://141.79.232.130:8005";

export const BI_BOHNERT_URL =
  import.meta.env.VITE_BI_BOHNERT_URL || "http://141.79.232.130:8007";

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: { "Content-Type": "application/json" },
});

export const biServiceApi = axios.create({
  baseURL: BI_SERVICE_URL,
  headers: { "Content-Type": "application/json" },
});

export const biGottsbergApi = axios.create({
  baseURL: BI_GOTTSBERG_URL,
  headers: { "Content-Type": "application/json" },
});

export const biBohnertApi = axios.create({
  baseURL: BI_BOHNERT_URL,
  headers: { "Content-Type": "application/json" },
});
