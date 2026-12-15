import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e-dev",
  workers: 1,
  outputDir: "test-results/dev",
  use: { baseURL: "http://localhost:3000", locale: "ko-KR" },
  webServer: {
    command: "NEXT_PUBLIC_KAKAO_MAP_JS_KEY=offline-test npm run dev",
    url: "http://localhost:3000/login",
    reuseExistingServer: false,
    timeout: 90000,
  },
});
