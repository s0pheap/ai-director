import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the page on :5173 and forwards the API to a running app
// (python -m desktop --no-browser, port 4760). Add ?mock to the URL to use sample data instead.
const target = process.env.OPENMONTAGE_DESKTOP_URL || "http://127.0.0.1:4760";

export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "../ui/dist", emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: {
    port: 5173,
    strictPort: true,
    proxy: Object.fromEntries(["/api", "/media", "/thumb"].map((p) => [p, { target, changeOrigin: true }])),
  },
});
