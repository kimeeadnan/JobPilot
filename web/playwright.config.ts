import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

const API = "http://127.0.0.1:8123";

export default defineConfig({
  testDir: "e2e",
  timeout: 20_000,
  workers: 1, // each one is a whole browser; keeps small machines alive
  use: { baseURL: "http://127.0.0.1:3123", trace: "retain-on-failure" },
  webServer: [
    {
      // Accounts on, in a throwaway database. Tests that don't log in are guests with their own tracker.
      command: `${process.env.PYTHON ?? ".venv/bin/python"} -m uvicorn tests.e2e_server:app --port 8123`,
      cwd: "..",
      env: {
        DATABASE_URL: process.env.TEST_DATABASE_URL ?? `sqlite:///${mkdtempSync(join(tmpdir(), "jobpilot-"))}/e2e.db`,
        GEMINI_API_KEY: "",
      },
      url: `${API}/api/health`,
    },
    {
      command: "npx next start --hostname 127.0.0.1 --port 3123",
      env: { API_URL: API, NEXT_TELEMETRY_DISABLED: "1" },
      url: "http://127.0.0.1:3123",
    },
  ],
});
