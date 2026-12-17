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
  await row.getByRole("button", { name: /^열람 확인$/ }).dblclick();
  await expect(row.getByRole("button", { name: /^조치 완료$/ })).toBeVisible();
  await page.waitForTimeout(1500);
  test.info().annotations.push({ type: "열람 요청 상태", description: acks.join(",") });
  expect(acks.filter((s) => s >= 500), "5xx 없음").toEqual([]);
  await expect(alerts(page), "오류 알림 없음").toHaveCount(0);
});

// P6c 주소 규칙: 탭·필터는 replaceState(기록 안 늘림), 상세를 처음 열 때만 pushState.
// 그래서 휴대폰 뒤로 가기는 먼저 상세(서랍)를 닫고, 그다음 뒤로 가기가 이전 화면이다. 이전 화면까지 뒤로 가기가 두 번을 넘으면 앱 버그.
const tabRe = (name: string) => new RegExp(`^${name} [\\d,]+$`);
const reportParam = /[?&]report=/;

test("[M-10][D-01] /m 새로고침: 탭·선택이 정상 기본값으로(깨짐 없음), 뒤로 가기", async ({ browser }) => {
  // 기본 탭이 아닌 '끝남'을 고른다(기본은 회신 대기 또는 진행 중, P6c). 끝남은 줄이 있어야 상세·뒤로 가기 경로까지 본다.
  const api = await staffApi("duty");
  const counts = (await (await api.get("/api/v1/reports?limit=1")).json()).counts;
  await api.dispose();
  const { page } = await open(browser, "duty");
  await page.goto("/ops/signal");
  await page.goto("/m");
  const done = page.getByRole("button", { name: tabRe("끝남") });
  await done.click();
  await expect(done).toHaveAttribute("aria-pressed", "true");
  await expect(page, "탭은 주소에 남는다(replaceState)").toHaveURL(/\/m\?(.*&)?tab=done/);
  const card = page.getByRole("article").first().getByRole("button").first();
  const opened = counts.done > 0;
  const back = page.getByRole("button", { name: /^\s*목록으로\s*$/ });
  if (opened) {
    await expect(card).toBeVisible();
    await card.click();
    await expect(page, "상세를 열면 주소에 report").toHaveURL(reportParam);
    await expect(back).toBeVisible();
  }
  test.info().annotations.push({ type: "끝남 줄", description: opened ? `${counts.done}건 → 상세 열고 새로고침` : "없음 → 탭만 고르고 새로고침" });
  await page.reload();
  // 새로고침 뒤: 주소에 있는 탭이 그대로, 눌린 탭은 하나, 상세도 주소대로.
  // 휴대폰 폭은 상세가 열리면 목록·탭을 숨긴다(M-10) → 탭은 상세를 닫은 뒤에 본다.
  await expect(page, "새로고침 뒤 주소의 탭 유지").toHaveURL(/[?&]tab=done/);
  const tabsShown = !opened || !test.info().project.use.isMobile;
  if (tabsShown) {
    await expect(done, "새로고침 뒤 탭 유지").toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: /^(확인 필요|처리할 것|회신 대기|끝남) [\d,]+$/, pressed: true })).toHaveCount(1);
  }
  if (opened) await expect(back, "새로고침 뒤 상세 유지").toBeVisible();
  await noBadText(page);
  let backs = 0;
  if (opened) {
    await page.goBack();
    backs++;
    await expect(page, "첫 뒤로 가기 = 상세 닫기(/m 에 머묾)").toHaveURL(/\/m(\?.*)?$/);
    await expect(page).not.toHaveURL(reportParam);
    await expect(back, "상세 닫힘").toHaveCount(0);
    await expect(done, "상세를 닫아도 탭 유지").toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: /^(확인 필요|처리할 것|회신 대기|끝남) [\d,]+$/, pressed: true }), "눌린 탭은 하나").toHaveCount(1);
  }
  await page.goBack();
  backs++;
  await expect(page, `뒤로 가기 ${backs}번에 이전 화면(/ops/signal)`).toHaveURL(/\/ops\/signal/);
  test.info().annotations.push({ type: "/m → 이전 화면까지 뒤로 가기", description: `${backs}번` });
  await page.goForward();
  await expect(page).toHaveURL(/\/m(\?.*)?$/);
  await expect(page.getByRole("button", { name: tabRe("끝남") })).toBeVisible();
});

test("[O-03][O-05] /ops 필터·서랍 상태에서 새로고침·뒤로", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops/signal");
  await page.goto("/ops");
  const list = page.locator("section").filter({ has: page.getByRole("heading", { name: /^신고 [\d,]+건$/ }) });
  const card = list.getByRole("article").first().getByRole("button").first();
  const drawer = page.getByRole("dialog", { name: /신고 상세/ });
  await expect(card).toBeVisible();
  const gu = page.getByRole("button", { name: /^자치구 인계 [\d,]+$/ });
  await gu.click();
  await expect(page, "필터는 주소에 남는다(replaceState)").toHaveURL(/[?&]status=escalated/);
  await page.getByRole("button", { name: /^처리할 것 [\d,]+$/ }).click();
  await expect(page).toHaveURL(/[?&]status=pending/);
  await card.click();
  await expect(drawer).toBeVisible();
  await expect(page, "서랍을 열면 주소에 report").toHaveURL(reportParam);
  await page.reload();
  await expect(page.getByRole("heading", { name: /^신고 [\d,]+건$/ })).toBeVisible();
  await expect(gu, "새로고침 뒤 필터 유지(해제)").toHaveAttribute("aria-pressed", "false");
  await expect(drawer, "새로고침 뒤 서랍도 주소대로 열린 채").toBeVisible();
  // 서랍 '닫기' = 상세 기록 하나 되돌리기 → /ops(report 없음)
  await drawer.getByRole("button", { name: /^\s*닫기\s*$/ }).click();
  await expect(drawer).toHaveCount(0);
  await expect(page).toHaveURL(/\/ops(\?.*)?$/);
  await expect(page).not.toHaveURL(reportParam);
  // 다시 열고 뒤로: 첫 뒤로 = 서랍 닫기, 다음 뒤로 = 이전 화면
  await card.click();
  await expect(drawer).toBeVisible();
  // 새로고침 뒤에는 Next 라우터 캐시에 '서랍 없는 목록' 조각이 없어서, 첫 뒤로 때 그 조각을 서버에서 다시 받는다(_rsc 요청).
  // 그 요청이 도는 동안(약 0.1~0.5초) 다음 뒤로를 누르면 Next 가 받기 실패로 보고 같은 주소를 다시 불러와 뒤로가 취소된다
  // (12/18 00시 8개 동시 반복 재현: 대기 0.04초 3~4/16 실패, 0.2초 8~13/16 실패). 새로고침 없이 열고 닫을 때는 이 요청이 없다.
  // 사람의 보통 속도(목록이 다시 그려진 걸 보고 누름)를 흉내 내 그 요청이 끝난 뒤 다음 뒤로를 누른다. 알려진 한계로 RESUME 에 적음.
  const rsc = page.waitForResponse((r) => r.url().includes("_rsc="), { timeout: 4000 }).catch(() => null);
  await page.goBack();
  await expect(drawer, "첫 뒤로 가기 = 서랍 닫기").toHaveCount(0);
  await expect(page).toHaveURL(/\/ops(\?.*)?$/);
  await expect(page).not.toHaveURL(reportParam);
  await rsc;
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(300);
  await page.goBack();
  await expect(page, "뒤로 가기 2번에 이전 화면(/ops/signal)").toHaveURL(/\/ops\/signal/);
  await page.goForward();
  await expect(page).toHaveURL(/\/ops(\?.*)?$/);
  await expect(drawer).toHaveCount(0);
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
  await expect(page.getByRole("button", { name: /열람 확인/ })).toBeVisible({ timeout: 15000 });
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
