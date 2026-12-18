import { defineConfig } from "@playwright/test";
import { join } from "node:path";
// 운영 주소 종단 시험. 실제 API·실제 DB·실제 AI·실제 카카오 지도.
// 운영에는 1초 1건 수준만 보낸다: workers 1, 순서대로.
// 로그인 상태·QR 토큰은 git이 무시하는 .qa-state/(DALBIT_E2E_STATE 로 바꿀 수 있다)에 둔다.
const base = process.env.BASE_URL ?? "https://dalbit-signal.vercel.app";
const shots = process.env.SHOTS_DIR ?? "../../.qa-state/e2e_prod/screens";
export default defineConfig({
  testDir: ".",
  testMatch: /.*\.spec\.ts/,
  globalSetup: "./global-setup.ts",
  timeout: 120000,
  expect: { timeout: 15000 },
  workers: 1,
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  outputDir: join(__dirname, "..", "..", ".qa-state", "e2e_prod", "pw-out"),
  metadata: { shots },
  use: {
    baseURL: base,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    actionTimeout: 15000,
    navigationTimeout: 30000,
  },
  projects: [
    {
      name: "m390",
      use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 },
    },
    {
      name: "d1440",
      use: { viewport: { width: 1440, height: 789 } },
    },
  ],
});
