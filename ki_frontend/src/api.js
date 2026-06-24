import axios from "axios";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:7000";

export const BI_SERVICE_URL =
  import.meta.env.VITE_BI_SERVICE_URL || "http://localhost:8003";

export const BI_CLIENT_B_URL =
  import.meta.env.VITE_BI_CLIENT_B_URL || "http://localhost:8005";

export const BI_CLIENT_C_URL =
  import.meta.env.VITE_BI_CLIENT_C_URL || "http://localhost:8007";

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: { "Content-Type": "application/json" },
});

export const biServiceApi = axios.create({
  baseURL: BI_SERVICE_URL,
  headers: { "Content-Type": "application/json" },
});

export const biClientBApi = axios.create({
  baseURL: BI_CLIENT_B_URL,
  headers: { "Content-Type": "application/json" },
});

export const biClientCApi = axios.create({
  baseURL: BI_CLIENT_C_URL,
  headers: { "Content-Type": "application/json" },
});
