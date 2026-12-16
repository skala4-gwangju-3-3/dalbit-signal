import { test, expect } from "@playwright/test";
import { assertClean, staffApi } from "./helpers";
import { ROLES } from "./paths";
// 준비 확인: 역할 5개 로그인 상태가 살아 있고 /me 역할이 맞다(X-01·API-12 기본).
test.afterEach(() => assertClean());

test("[X-01][API-12] 준비: 역할 5개 세션이 살아 있고 /me 역할이 맞다", async () => {
  test.skip(test.info().project.name !== "d1440", "API만 보는 시험이라 한 화면 폭에서만 돈다");
  const want: Record<string, string> = { merchant1: "merchant", merchant2: "merchant", duty: "duty", ops: "ops", gu: "gu" };
  for (const role of ROLES) {
    const api = await staffApi(role);
    const r = await api.get("/api/v1/me");
    expect(r.status(), role).toBe(200);
    expect((await r.json()).role).toBe(want[role]);
    await api.dispose();
  }
});
