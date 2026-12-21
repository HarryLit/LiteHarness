import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export default defineConfig({
  testDir: "./desktop-tests",
  workers: 1,
  use: { baseURL: "http://127.0.0.1:5173", channel: process.platform === "win32" ? "msedge" : undefined },
  webServer: [
    { command: `"${python}" -m apps.desktop.backend.dev_server`, cwd: root,
      url: "http://127.0.0.1:8002/api/desktop/status", reuseExistingServer: true, timeout: 60_000 },
    { command: "npm run dev:desktop:web -- --strictPort", cwd: root,
      url: "http://127.0.0.1:5173", reuseExistingServer: true, timeout: 30_000 },
  ],
});
