import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const directory = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(directory, "../..");
const python = path.join(
  root,
  ".venv",
  process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 30_000,
  use: {
    baseURL: "http://127.0.0.1:5174",
    channel: process.platform === "win32" ? "msedge" : undefined,
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: `"${python}" -m uvicorn tests.web_api_server:app --host 127.0.0.1 --port 8001`,
      cwd: root,
      url: "http://127.0.0.1:8001/api/health",
      timeout: 30_000,
    },
    {
      command: "npm run dev -- --port 5174 --strictPort --bypass-lock",
      cwd: directory,
      env: { VITE_API_TARGET: "http://127.0.0.1:8001" },
      url: "http://127.0.0.1:5174",
      timeout: 30_000,
    },
  ],
});
