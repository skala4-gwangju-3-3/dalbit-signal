import { defineConfig } from "@playwright/test";
const mock = process.env.NEXT_PUBLIC_API_MOCKING === "on";
if (!mock && !process.env.BASE_URL) throw Error("BASE_URL을 지정하세요");
export default defineConfig({
  testDir: "./e2e",
  timeout: 65000,
  expect: { timeout: 10000 },
  workers: 3,
  fullyParallel: true,
  reporter: "list",
  retries: 0,
  use: {
    baseURL: mock ? "http://localhost:3000" : process.env.BASE_URL,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    viewport: { width: 390, height: 844 },
    screenshot: "only-on-failure",
  },
  webServer: mock
    ? {
        command:
          "NEXT_PUBLIC_KAKAO_MAP_JS_KEY= npm run build && npm start -- -p 3000",
        url: "http://localhost:3000/login",
        reuseExistingServer: false,
        timeout: 120000,
      }
    : undefined,
});
