import { test, expect } from "@playwright/test";
import { assertClean, createReport, kstStamp, open, qrToken, QA_TAG, reportId, shot, staffApi, track } from "./helpers";
import { alerts, freshLogin, noBadText, RECEIPT } from "./helpers_ui";
import { psql } from "./paths";
// 새로고침·뒤로/앞으로·중복 클릭·세션 만료·로그아웃(X-01·X-02·R-04·M-06).
test.afterEach(() => assertClean());

test("[R-10][R-11] /s 새로고침·뒤로/앞으로: 같은 신고·4단계 유지", async ({ browser }) => {
  const c = await createReport("새로고침 점검 — 골목 쓰레기(70_nav)");
  const { page } = await open(browser, null);
  await page.goto("/r/" + qrToken());
  await expect(page.getByRole("button", { name: /보내기/ })).toBeVisible();
  await page.goto(c.statusPath);
  await expect(page.locator("body")).toContainText(c.code);
  const steps = await page.locator(".steps li").count();
  await page.reload();
  await expect(page.locator("body")).toContainText(c.code);
  await expect(page.locator(".steps li")).toHaveCount(steps);
  await page.goBack();
  await expect(page).toHaveURL(/\/r\//);
  await expect(page.getByRole("button", { name: /보내기/ })).toBeVisible();
  await page.goForward();
  await expect(page.locator("body")).toContainText(c.code);
  await noBadText(page);
});

test("[R-04][R-06] '보내기' 두 번 빠르게 눌러도 신고 하나(DB 대조)", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/r/" + qrToken());
  const uniq = `중복클릭${Date.now().toString(36)}`;
  await page.getByLabel(/신고 내용/).fill(`${QA_TAG} ${uniq} ${kstStamp()} 가게 앞 쓰레기`);
  const send = page.getByRole("button", { name: /^보내기$/ });
  await send.dblclick();
  const h = page.locator(".receipt-code").filter({ hasText: RECEIPT });
  await expect(h).toBeVisible({ timeout: 5000 });
  const code = (await h.innerText()).trim();
  track(code);
  await page.waitForTimeout(2000);
  const n = psql(`select count(*) from app.reports where text_masked like '%${uniq}%'`);
  expect(n, "같은 글로 만들어진 신고 수").toBe("1");
  // 내 신고 목록(localStorage)도 하나만
  const my = await page.evaluate(() => localStorage.getItem("dalbit.my"));
  expect((my?.match(new RegExp(code, "g")) ?? []).length, "내 신고 목록 중복").toBeLessThanOrEqual(1);
  await page.goBack();
  await expect(page.locator("body"), "뒤로 가면 신고 화면(깨짐 없음)").toBeVisible();
  await noBadText(page);
  await shot(page, "70-중복클릭-뒤로");
});

test("[M-03][M-06] '열람' 두 번 눌러도 오류 알림·500 없음", async ({ browser }) => {
  const c = await createReport("중복 열람 점검 — 소음(70_nav)");
  const { page, w } = await open(browser, "merchant1");
  w.allow(/\/ack$/); // 두 번째 요청이 나가면 409 가 의도된 응답
  await page.goto("/m");
  const row = page.locator("article").filter({ hasText: c.code });
  await expect(row).toBeVisible({ timeout: 15000 });
  const acks: number[] = [];
  page.on("response", (r) => r.url().endsWith("/ack") && acks.push(r.status()));
  await row.getByRole("button", { name: /^열람$/ }).dblclick();
  await expect(row.getByRole("button", { name: /^조치 완료$/ })).toBeVisible();
  await page.waitForTimeout(1500);
  test.info().annotations.push({ type: "열람 요청 상태", description: acks.join(",") });
  expect(acks.filter((s) => s >= 500), "5xx 없음").toEqual([]);
  await expect(alerts(page), "오류 알림 없음").toHaveCount(0);
});

test("[M-10][D-01] /m 새로고침: 탭·선택이 정상 기본값으로(깨짐 없음), 뒤로 가기", async ({ browser }) => {
  const { page } = await open(browser, "duty");
  await page.goto("/ops/signal");
  await page.goto("/m");
  const tabs = page.locator(".tabs").getByRole("button");
  await tabs.filter({ hasText: /회신 대기/ }).click();
  const first = page.locator(".listing article .record").first();
  if (await first.count()) {
    await first.click();
    await expect(page.locator(".details").getByRole("heading", { level: 2 }).first()).toBeVisible();
  }
  await page.reload();
  await expect(page.locator('.tabs [aria-pressed="true"]')).toHaveCount(1);
  const kept = await page.locator('.tabs [aria-pressed="true"]').innerText();
  test.info().annotations.push({ type: "/m 새로고침 뒤 탭", description: kept + (/회신 대기/.test(kept) ? " (유지)" : " (기본으로 돌아감)") });
  await noBadText(page);
  await page.goBack();
  await expect(page).toHaveURL(/\/ops\/signal/);
  await page.goForward();
  await expect(page).toHaveURL(/\/m$/);
  await expect(page.locator(".tabs")).toBeVisible();
});

test("[O-03][O-05] /ops 필터·서랍 상태에서 새로고침·뒤로", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops/signal");
  await page.goto("/ops");
  await expect(page.locator(".panel article").first()).toBeVisible();
  await page.getByRole("checkbox", { name: /자치구 인계/ }).check();
  await page.getByRole("checkbox", { name: /자치구 인계/ }).uncheck();
  await page.locator(".panel article .record").first().click();
  await expect(page.getByRole("dialog", { name: /신고 상세/ })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: /^신고 \d{1,3}(?:,\d{3})*건$/ })).toBeVisible();
  test.info().annotations.push({ type: "/ops 새로고침 뒤 서랍", description: (await page.getByRole("dialog").count()) ? "열린 채" : "닫힘" });
  await page.locator(".panel article .record").first().click();
  await expect(page.getByRole("dialog", { name: /신고 상세/ })).toBeVisible();
  await page.goBack();
  // 서랍이 히스토리를 쓰지 않으므로 뒤로 = 이전 화면
  test.info().annotations.push({ type: "/ops 서랍 열고 뒤로", description: page.url() });
  await expect(page.locator("main")).toBeVisible();
  await noBadText(page);
});

test("[O-14][O-16] /ops/signal 탭·날짜 고른 뒤 새로고침: 정상 화면", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops/signal");
  const tabs = page.locator(".tabs").getByRole("button");
  await tabs.filter({ hasText: /15시/ }).click();
  const y = new Date(Date.now() + 9 * 3600e3 - 86400e3).toISOString().slice(0, 10);
  await page.getByLabel("날짜").fill(y);
  await page.reload();
  await expect(page.locator('.tabs [aria-pressed="true"]')).toHaveCount(1);
  test.info().annotations.push({
    type: "/ops/signal 새로고침 뒤",
    description: `탭=${await page.locator('.tabs [aria-pressed="true"]').innerText()} 날짜=${await page.getByLabel("날짜").inputValue()}`,
  });
  await noBadText(page);
});

test("[P-02][DEMO-08] /try 진행 중 새로고침: 깨짐 없음(체험 1회)", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/try");
  // 배포판마다 안내 문구가 다르다(P6 진행 중) → 예시 단추 대신 입력 칸(라벨 '신고 내용')에 직접 쓴다
  const example = page.getByRole("button", { name: /예시 문장/ });
  if (await example.count()) await example.click();
  else await page.getByLabel(/신고 내용/).fill(`${QA_TAG} 체험 새로고침 시험: 가게 앞 음악이 커요`);
  const go = page.locator("button.primary.big");
  await go.click();
  // 시작되면 다음 할 일이 가게 '열람'이 된다
  await expect(page.getByRole("button", { name: /열람/ })).toBeVisible({ timeout: 15000 });
  await shot(page, "70-체험-2단계");
  await page.reload();
  await expect(page.locator("main")).toBeVisible();
  test.info().annotations.push({ type: "/try 새로고침 뒤 제목", description: (await page.locator("h1").first().innerText()) });
  await noBadText(page);
});

test("[X-01] 세션 쿠키가 망가지면 /m·/ops → /login(깨짐 없음)", async ({ browser }) => {
  const { page, w } = await open(browser, null);
  w.allow(/\/api\/v1\//);
  const host = new URL(test.info().project.use.baseURL!).hostname;
  await page.context().addCookies([{ name: "dalbit_session", value: "qa-broken-" + "x".repeat(40), domain: host, path: "/", httpOnly: true, secure: true, sameSite: "Lax" }]);
  for (const path of ["/m", "/ops"]) {
    await page.goto(path);
    await expect(page, path).toHaveURL(/\/login(\?next=)?/, { timeout: 15000 });
    await expect(page.getByLabel("이메일")).toBeVisible();
    await noBadText(page);
  }
  await shot(page, "70-세션만료");
});

test("[X-02] 로그아웃 → /login, 보호 화면은 다시 /login", async ({ browser }) => {
  const state = await freshLogin("merchant1"); // 공유 세션은 건드리지 않는다
  const ctx = await browser.newContext({ ...test.info().project.use, storageState: state });
  const page = await ctx.newPage();
  const errs: string[] = [];
  page.on("pageerror", (e) => errs.push(e.message));
  await page.goto("/m");
  await page.getByRole("button", { name: /^로그아웃$/ }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/m");
  await expect(page).toHaveURL(/\/login\?next=%2Fm/);
  await page.goBack();
  await expect(page).toHaveURL(/\/login/);
  expect(errs).toEqual([]);
  await ctx.close();
});
