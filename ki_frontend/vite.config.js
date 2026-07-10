import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Proxy targets default to localhost (native `npm run dev` on the host,
// reaching containers via their published ports). When this dev server
// itself runs inside docker-compose, override via env vars to the
// compose service names instead (e.g. PROXY_API_TARGET=http://backend:7000)
// so the Node proxy process can resolve sibling containers on the network.
const PROXY_API_TARGET = process.env.PROXY_API_TARGET || "http://localhost:7000"
const PROXY_BI_TARGET = process.env.PROXY_BI_TARGET || "http://localhost:8003"
const PROXY_BI_CLIENT_B_TARGET = process.env.PROXY_BI_CLIENT_B_TARGET || "http://localhost:8005"
const PROXY_BI_CLIENT_C_TARGET = process.env.PROXY_BI_CLIENT_C_TARGET || "http://localhost:8007"

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  optimizeDeps: {
    include: ["plotly.js-dist-min"],
  },
  server: {
    host: true,
    // Quick-tunnel hostnames are random, so allow the whole suffix.
    allowedHosts: [".trycloudflare.com"],
    // Lets the relative VITE_API_BASE_URL=/api work when the dev server is
    // accessed directly on :5173 (VPN users), without nginx in front.
    proxy: {
      "/api": {
        target: PROXY_API_TARGET,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      "/bi-client-b": {
        target: PROXY_BI_CLIENT_B_TARGET,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/bi-client-b/, ""),
      },
      "/bi-client-c": {
        target: PROXY_BI_CLIENT_C_TARGET,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/bi-client-c/, ""),
      },
      "/bi": {
        target: PROXY_BI_TARGET,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/bi/, ""),
      },
    },
  },
})
