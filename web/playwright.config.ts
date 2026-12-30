import { defineConfig } from "@playwright/test";

const API = "http://127.0.0.1:8123";

export default defineConfig({
  testDir: "e2e",
  timeout: 20_000,
  workers: 2,
  use: { baseURL: "http://127.0.0.1:3123", trace: "retain-on-failure" },
  webServer: [
    {
      // In-memory tracker: every test's browser gets its own.
      command: ".venv/bin/uvicorn tests.e2e_server:app --port 8123",
      cwd: "..",
      env: { JOBPILOT_DB: ":memory:", GEMINI_API_KEY: "" },
      url: `${API}/api/config`,
    },
    {
      command: "npx next start --hostname 127.0.0.1 --port 3123",
      env: { API_URL: API, NEXT_TELEMETRY_DISABLED: "1" },
      url: "http://127.0.0.1:3123",
    },
  ],
});
