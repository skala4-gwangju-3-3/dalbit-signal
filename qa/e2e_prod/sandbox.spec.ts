import { test, expect, type Page } from "@playwright/test";
import { join } from "node:path";
import { STATE } from "./global-setup";
// 셀프 체험(/try): 한 휴대폰으로 주민 → 가게 → 당번 → 회신. 본 상황판(운영 목록·지표·알림)에 안 섞이는지.
// 스위치 features.sandbox 가 꺼져 있으면 건너뛴다. 체험 신고는 is_sandbox(하루 뒤 자동 보관).
const errors: string[] = [];
const button = (p: Page, name: string) => p.getByRole("button", { name, exact: true });
test.beforeEach(() => {
  errors.length = 0;
});
test.afterEach(() => {
  expect(errors, "콘솔 오류 0").toEqual([]);
});

test("셀프 체험: 한 화면에서 민원→열람→조치→초안→승인, 본 상황판에 안 섞임", async ({ browser, request }) => {
  const cfg = await (await request.get("/api/v1/public/config")).json();
  test.skip(!cfg.features?.sandbox, "features.sandbox 꺼짐");
  const ctx = await browser.newContext({ ...test.info().project.use });
  const p = await ctx.newPage();
  p.on("console", (m) => {
    if (m.type() === "error") errors.push(`${m.text()} @ ${p.url()}`);
  });
  p.on("pageerror", (e) => errors.push(`pageerror ${e.message}`));
  const mark = `체험${Date.now().toString(36).slice(-5)}`;
  await p.goto("/try");
  await expect(p.getByRole("heading", { name: "지금은 민원인 역할입니다" })).toBeVisible();
  await p.getByRole("textbox").fill(`[${mark}] 가게 앞 음악 소리가 너무 커요`);
  const t0 = Date.now();
  await button(p, "보내기").click();
  await expect(p.getByRole("heading", { name: "지금은 가게 역할입니다" })).toBeVisible({ timeout: 5000 });
  await button(p, "열람").click();
  await expect(button(p, "조치 완료")).toBeVisible();
  await button(p, "조치 완료").click();
  await expect(p.getByRole("heading", { name: "지금은 상생지원단 역할입니다" })).toBeVisible();
  await button(p, "초안 만들기").click();
  await expect(button(p, "승인")).toBeVisible();
  const draft = await p.getByRole("textbox").inputValue();
  expect(draft.length, "초안 글").toBeGreaterThan(5);
  await button(p, "승인").click();
  await expect(p.getByRole("heading", { name: "지금은 민원인 역할입니다" })).toBeVisible();
  await expect(p.locator("main")).toContainText(draft.slice(0, 10));
  const totalMs = Date.now() - t0;
  test.info().annotations.push({ type: "체험 한 바퀴(보내기→회신 표시)", description: `${totalMs} ms` });
  const [sw, cw] = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  expect(sw, "가로 넘침").toBeLessThanOrEqual(cw);
  await p.screenshot({ path: join(__dirname, "..", "..", ".qa-state", "e2e_prod", "screens", `${test.info().project.name}-S5-체험.png`), fullPage: true });

  // 본 상황판에 안 섞임: 운영 계정으로 목록·지표·알림에 표식 글이 없다
  const ops = await browser.newContext({ storageState: join(STATE, "ops.json") });
  const h = { "X-Requested-With": "dalbit-web" };
  const list = await (await ops.request.get("/api/v1/reports?limit=200", { headers: h })).text();
  expect(list.includes(mark), "운영 목록에 체험 민원 없음").toBe(false);
  const notes = await (await ops.request.get("/api/v1/notifications", { headers: h })).text();
  expect(notes.includes(mark), "알림에 체험 민원 없음").toBe(false);
  const op = await ops.newPage();
  await op.goto("/ops");
  await expect(op.locator("main")).toBeVisible();
  await op.waitForTimeout(2000);
  expect(await op.locator("body").innerText(), "운영 화면 글에 체험 민원 없음").not.toContain(mark);
  await ops.close();
  await ctx.close();
});
