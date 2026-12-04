import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

// `--mode pages` builds the static showcase for GitHub Pages: served under
// /capstone/, no backend, every "ask" opens the run-it-locally panel.
export default defineConfig(({ mode }) => ({
  base: mode === "pages" ? "/capstone/" : "/",
  build: { outDir: mode === "pages" ? "dist-pages" : "dist" },
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    port: 5173,
    // Same-origin in dev so the SSE stream is not a cross-origin request.
    proxy: {
      "/api": { target: "http://localhost:8000", changeOrigin: true },
    },
  },
}));
