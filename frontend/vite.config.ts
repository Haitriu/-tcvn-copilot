import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: gọi API qua proxy /api → http://127.0.0.1:8000 (bỏ tiền tố /api).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
});
