import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Développement : `npm run dev` sert l'interface sur http://localhost:5173 et relaie /api vers l'API (port 8000).
// Production : `npm run build` produit dist/, servi directement par l'application (python scripts/run.py).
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
