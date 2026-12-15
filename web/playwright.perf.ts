import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  testMatch: "performance.spec.ts",
  outputDir: "test-results/perf",
  workers: 1,
  timeout: 60000,
  use: {
    baseURL: "http://localhost:3123",
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
  },
  webServer: {
    command: "npm run build && node scripts/mock.mjs && npm start -- -p 3123",
    url: "http://localhost:3123/login",
    reuseExistingServer: false,
    timeout: 120000,
  },
});
