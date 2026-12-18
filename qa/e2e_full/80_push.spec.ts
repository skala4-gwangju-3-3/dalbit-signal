// Run the same browser contracts on the deployed UI. All /api/ calls are
// intercepted; no real staff session, notification delivery or roster writes.
import { test } from "@playwright/test";
import { p10Tests } from "../../web/e2e/push";

// 운영 vercel.json 은 dalbit_session 쿠키가 없으면 /m·/ops 를 엣지에서 /login 으로
// 307 보낸다(목 빌드에는 이 단계가 없다). 가짜 쿠키는 이 엣지 검사만 통과시키고,
// /api/ 호출은 p10.ts 가 전부 가로채므로 실제 서버에 닿지 않는다.
test.beforeEach(async ({ context, baseURL }) => {
  await context.addCookies([
    {
      name: "dalbit_session",
      value: "e2e-mock-only",
      url: baseURL ?? "https://dalbit-signal.vercel.app",
    },
  ]);
});

p10Tests();
