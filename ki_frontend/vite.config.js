import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  optimizeDeps: {
    include: ["plotly.js-dist-min"],
  },
  server: {
    // Quick-tunnel hostnames are random, so allow the whole suffix.
    allowedHosts: [".trycloudflare.com"],
    // Lets the relative VITE_API_BASE_URL=/api work when the dev server is
    // accessed directly on :5173 (VPN users), without nginx in front.
    proxy: {
      "/api": {
        target: "http://141.79.232.130:7000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      "/bi-Ahrenfeld": {
        target: "http://141.79.232.130:8005",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/bi-Ahrenfeld/, ""),
      },
      "/bi-Falkner": {
        target: "http://141.79.232.130:8007",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/bi-Falkner/, ""),
      },
      "/bi": {
        target: "http://141.79.232.130:8003",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/bi/, ""),
      },
    },
  },
})
