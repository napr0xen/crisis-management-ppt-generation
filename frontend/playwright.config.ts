import { randomBytes } from "node:crypto";
import { defineConfig } from "@playwright/test";

// one random token per run, shared by the throwaway backend and the browser
process.env.E2E_TOKEN ??= randomBytes(32).toString("hex");

export default defineConfig({
  testDir: "e2e",
  timeout: 15 * 60_000, // a real local-LLM generation
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:8010",
    channel: "chrome",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: ".venv/bin/python frontend/e2e/serve.py",
    cwd: "..",
    url: "http://127.0.0.1:8010/v1/health",
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
