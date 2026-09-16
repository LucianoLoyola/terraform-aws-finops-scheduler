/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Bundle is built into the backend's static/ directory so the Lambda can
// serve the SPA directly. base "/" keeps asset URLs absolute.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "../backend/static",
    emptyOutDir: true,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "src/test/setup.ts",
    css: false,
  },
});
