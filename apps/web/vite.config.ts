import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.VITE_API_TARGET ?? (mode === "desktop" ? "http://127.0.0.1:8002" : "http://127.0.0.1:8000"), xfwd: true, changeOrigin: mode === "desktop" } },
  },
}));
