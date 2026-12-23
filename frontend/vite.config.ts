import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import cesium from "vite-plugin-cesium";

// Dev: gọi API qua proxy /api → http://127.0.0.1:8000 (bỏ tiền tố /api).
export default defineConfig({
  plugins: [react(), cesium()],
  preview: { allowedHosts: [".app.github.dev"] },
  server: { proxy: { "/api": { target: process.env.API_TARGET ?? "http://127.0.0.1:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
});
