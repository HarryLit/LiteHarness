import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => ({
  // 资源引用一律用相对路径，部署在反向代理前缀（如 /agent-liteharness-web/）下也能正确加载。
  base: "./",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.VITE_API_TARGET ?? (mode === "desktop" ? "http://127.0.0.1:8002" : "http://127.0.0.1:8000"), xfwd: true, changeOrigin: mode === "desktop" } },
  },
}));
