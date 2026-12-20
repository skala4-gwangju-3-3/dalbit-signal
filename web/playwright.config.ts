import { defineConfig } from "@playwright/test";
const mock = process.env.NEXT_PUBLIC_API_MOCKING === "on";
// 기본은 3000번. 다른 서버가 3000을 쓰고 있으면 E2E_PORT로 바꾼다(mock 모드 전용).
const port = Number(process.env.E2E_PORT || 3000);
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
    baseURL: mock ? `http://localhost:${port}` : process.env.BASE_URL,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    viewport: { width: 390, height: 844 },
    screenshot: "only-on-failure",
  },
  webServer: mock
    ? {
        command:
          `NEXT_PUBLIC_KAKAO_MAP_JS_KEY= npm run build && npm start -- -p ${port}`,
        url: `http://localhost:${port}/login`,
        // 이미 같은 포트에 mock 빌드를 띄워 두었다면 E2E_REUSE=1로 다시 빌드하지 않고 그 서버를 쓴다.
        reuseExistingServer: !!process.env.E2E_REUSE,
        timeout: 120000,
      }
    : undefined,
});
