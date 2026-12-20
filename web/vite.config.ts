import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the SPA runs on :5173 and reaches the API and Keycloak through the
// stack's gateway on :8080, so the browser sees a single origin.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": "http://localhost:8080",
      "/auth": "http://localhost:8080",
    },
  },
  build: { outDir: "dist", sourcemap: false },
  test: { environment: "jsdom" },
});
