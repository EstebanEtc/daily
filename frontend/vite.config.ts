import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Development: `npm run dev` serves the UI on http://localhost:5173 and proxies /api to the API (port 8000).
// Production: `npm run build` outputs dist/, served directly by the app (python scripts/run.py).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    css: false,
  },
});
