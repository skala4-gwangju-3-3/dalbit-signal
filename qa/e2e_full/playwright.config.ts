import { defineConfig } from "@playwright/test";
import { join } from "node:path";
// 전 기능 종단 시험(운영 주소 대상). 실제 API·DB·AI.
// 운영에는 1초 1건 수준만 보낸다: workers 1, 순서대로.
// 태그: @reset(시연 초기화·시간 이동 — 마지막에 따로), @lockout(로그인 잠금 — 맨 마지막).
// 로그인 상태·QR 토큰·만든 신고 번호는 git이 무시하는 .qa-state/(QA_STATE 로 바꿀 수 있다)에 둔다.
const base = process.env.BASE_URL ?? "https://dalbit-signal.vercel.app";
const scratch = process.env.QA_OUT ?? join(__dirname, "..", "..", ".qa-state", "e2e_full");
// 운영(localhost가 아닌 주소)에서는 @reset·@lockout 을 ALLOW_PROD_RESET=1 일 때만 돌린다(시연판 보호).
const isLocal = /localhost|127\.0\.0\.1|\[::1\]/.test(base);
const guardProd = !isLocal && process.env.ALLOW_PROD_RESET !== "1";
export default defineConfig({
  testDir: ".",
  testMatch: /.*\.spec\.ts/,
  grepInvert: guardProd ? /@reset|@lockout/ : undefined,
  globalSetup: "./global-setup.ts",
  globalTeardown: "./global-teardown.ts",
  timeout: 120000,
  expect: { timeout: 15000 },
  workers: 1,
  fullyParallel: false,
  retries: 0,
  reporter: [["list"], ["json", { outputFile: process.env.QA_JSON ?? `${scratch}/e2e_full.json` }]],
  outputDir: `${scratch}/pw-out`,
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
