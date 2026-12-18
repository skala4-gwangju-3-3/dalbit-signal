import { test, expect } from "@playwright/test";
import { join } from "node:path";
import { STATE } from "./global-setup";
// 기간 리포트(운영 화면): 숫자는 DB, 문장은 luna(숫자 대조 통과분만). 스위치 features.report_narrative.
// 문장 속 숫자가 표(API metrics)에 있는 값인지 이 시험에서도 다시 본다. 꺼져 있으면 버튼이 없어야 한다.
const errors: string[] = [];
test.afterEach(() => {
  expect(errors, "콘솔 오류 0").toEqual([]);
});

test("기간 리포트: 운영 화면 버튼 → 표 + 숫자 대조 통과 문장", async ({ browser, request }) => {
  const cfg = await (await request.get("/api/v1/public/config?c1=" + Date.now())).json();
  const ctx = await browser.newContext({ ...test.info().project.use, storageState: join(STATE, "ops.json") });
  const p = await ctx.newPage();
  p.on("console", (m) => {
    if (m.type() === "error") errors.push(`${m.text()} @ ${p.url()}`);
  });
  p.on("pageerror", (e) => errors.push(`pageerror ${e.message}`));
  await p.goto("/ops");
  const trigger = p.getByRole("button", { name: "최근 7일 리포트" });
  if (!cfg.features?.report_narrative) {
    await p.waitForTimeout(3000);
    await expect(trigger).toHaveCount(0);
    return;
  }
  await expect(trigger).toBeVisible({ timeout: 20000 });
  const t0 = Date.now();
  await trigger.click();
  const dialog = p.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("heading", { name: "요약", exact: true })).toBeVisible({ timeout: 10000 });
  test.info().annotations.push({ type: "리포트 문장 표시", description: `${Date.now() - t0} ms` });
  const text = await dialog.innerText();
  // 문장 속 숫자가 API 표에 있는 값인지(화면에 보이는 숫자 = DB)
  const now = new Date(Date.now() + 9 * 3600e3);
  const to = now.toISOString().slice(0, 10);
  const from = new Date(now.getTime() - 6 * 86400e3).toISOString().slice(0, 10);
  const r = await ctx.request.get(`/api/v1/metrics/report?from=${from}&to=${to}`, { headers: { "X-Requested-With": "dalbit-web" } });
  expect(r.status()).toBe(200);
  const body = await r.json();
  expect(body.narrative_checked).toBe(true);
  expect(text).toContain(String(body.metrics.received));
  const [sw, cw, sh, ch] = await p.evaluate(() => [
    document.documentElement.scrollWidth,
    document.documentElement.clientWidth,
    document.documentElement.scrollHeight,
    document.documentElement.clientHeight,
  ]);
  expect(sw, "가로 넘침").toBeLessThanOrEqual(cw);
  if (test.info().project.name === "d1440") expect(sh, "세로 넘침(1440×789)").toBeLessThanOrEqual(ch);
  await p.screenshot({ path: join(__dirname, "..", "..", ".qa-state", "e2e_prod", "screens", `${test.info().project.name}-C1-리포트.png`) });
  await ctx.close();
});
