import { defineConfig } from "@playwright/test";
// 기본은 3000번. 다른 서버가 3000을 쓰고 있으면 E2E_PORT로 바꾼다.
// 지도 허용 출처(src/lib/kakao-origins.ts)도 같은 주소로 알려, 포트가 달라도 카카오 대체 목록 시험이 돈다.
const port = Number(process.env.E2E_PORT || 3000);
const origin = `http://localhost:${port}`;
export default defineConfig({
  testDir: "./e2e-dev",
  workers: 1,
  outputDir: "test-results/dev",
  use: { baseURL: origin, locale: "ko-KR" },
  webServer: {
    command: `NEXT_PUBLIC_KAKAO_MAP_JS_KEY=offline-test NEXT_PUBLIC_KAKAO_ORIGINS=${origin} npm run dev -- -p ${port}`,
    url: `${origin}/login`,
    reuseExistingServer: false,
    timeout: 90000,
  },
});
