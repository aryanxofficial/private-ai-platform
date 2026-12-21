import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the SPA runs on :5173 and reaches the API and Keycloak through the
// stack's HTTPS gateway on :8443 (its local CA is not trusted by Node, hence secure: false,
// for this dev proxy only).
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": { target: "https://localhost:8443", secure: false },
      "/auth": { target: "https://localhost:8443", secure: false },
    },
  },
  build: { outDir: "dist", sourcemap: false },
  test: { environment: "jsdom" },
});
