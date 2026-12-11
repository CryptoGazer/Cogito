import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// Dev: `npm run dev` on :5173 with the API proxied to `most serve` (:8765 by default). When it runs on another port
// (`most serve --port 8799`), say so here too: `MOST_API=http://127.0.0.1:8799 npm run dev`.
// Build: hub/dist, served by `most serve` itself, on whatever port it has.
export default defineConfig(({ mode }) => {
  const api = loadEnv(mode, ".", "MOST_").MOST_API || "http://127.0.0.1:8765";
  return {
    plugins: [react()],
    server: { proxy: { "/api": api, "/health": api } },
    build: { outDir: "dist", emptyOutDir: true },
  };
});
