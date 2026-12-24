import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import cesium from "vite-plugin-cesium";

// Dev: gọi API qua proxy /api → http://127.0.0.1:8000 (bỏ tiền tố /api).
export default defineConfig({
  plugins: [react(), cesium()],
  // Khai trước để lần đầu mở Xưởng 3D ở máy chủ phát triển không phải tải lại cả trang.
  optimizeDeps: { include: ["three", "occt-import-js", ...["controls/OrbitControls", "environments/RoomEnvironment", "utils/BufferGeometryUtils", "loaders/STLLoader",
    "loaders/3MFLoader", "loaders/OBJLoader", "loaders/GLTFLoader"].map(name => `three/addons/${name}.js`)] },
  preview: { allowedHosts: [".app.github.dev"] },
  server: { proxy: { "/api": { target: process.env.API_TARGET ?? "http://127.0.0.1:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
});
