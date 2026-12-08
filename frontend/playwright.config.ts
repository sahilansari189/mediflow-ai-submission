import { defineConfig } from "@playwright/test";

const frontend = process.env.PW_FRONTEND_URL ?? "http://127.0.0.1:3000";
const api = process.env.PW_API_URL ?? "http://127.0.0.1:8000";
const python = process.env.PW_PYTHON ?? "python";
const frontendPort = Number(new URL(frontend).port || 3000);
const apiPort = Number(new URL(api).port || 8000);

export default defineConfig({
  testDir: "./tests",
  timeout: 90000,
  expect: { timeout: 15000 },
  workers: 1,
  use: {
    baseURL: frontend,
    browserName: "chromium",
    channel: process.env.PW_BROWSER_CHANNEL,
    viewport: { width: 1440, height: 1050 },
    trace: "retain-on-failure",
  },
  webServer: [
    { command: `"${python}" -m uvicorn app.main:app --host 127.0.0.1 --port ${apiPort}`, cwd: "../backend",
      url: api + "/healthz", reuseExistingServer: !process.env.CI, timeout: 90000,
      env: { SCHEDULE_HOURS: "0" } },
    { command: `npm run start -- --hostname 127.0.0.1 --port ${frontendPort}`, cwd: ".",
      url: frontend, reuseExistingServer: !process.env.CI, timeout: 90000,
      env: { HOSTNAME: "127.0.0.1", PORT: String(frontendPort) } },
  ],
});
