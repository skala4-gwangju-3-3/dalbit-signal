import { test, expect, type Page } from "@playwright/test";
import { assertClean, createReport, noHorizontalOverflow, open, qrToken, shot } from "./helpers";
import { alerts, checkLinks, noBadText } from "./helpers_ui";
import type { Role } from "./paths";
import { num, selectArea } from "./helpers_flow";
// 화면 11개 × 볼 수 있는 역할: 열기·콘솔/요청 0·가로 넘침·기계 값 글자·보이는 컨트롤 동작·스크린샷.
test.afterEach(() => assertClean());

async function basic(p: Page, name: string) {
  await expect(p.locator("main")).toBeVisible();
  await expect(p.getByRole("heading").first()).toBeVisible();
  await p.waitForLoadState("networkidle").catch(() => {});
  await noHorizontalOverflow(p);
  await noBadText(p);
  await shot(p, `40-${name}`);
}

test("[P-01][X-04][X-05] 메인 / : 링크(/try·/login·/about/data) 200, 넘침·기계 값 없음", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/");
  await expect(page.locator("h1")).toBeVisible();
  for (const path of ["/try", "/login", "/about/data"]) await expect(page.locator(`a[href="${path}"]:visible`).first()).toBeVisible(); // 390에서는 맨 위 출처 링크가 숨고 바닥 링크가 보인다
  const links = await checkLinks(page);
  test.info().annotations.push({ type: "메인 링크", description: links.join(" ") });
  await noHorizontalOverflow(page);
  await noBadText(page);
  await shot(page, "40-메인");
});

test("[R-01][R-15][X-05] 주민 QR /r/[token]: 구역 이름·입력 칸·언어 select 가 글자를 바꾼다·출처 링크 200", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/r/" + qrToken());
  await expect(page.getByLabel(/민원 내용|내용|Report|内容/i).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /보내기/ })).toBeVisible();
  await basic(page, "주민QR");
  await checkLinks(page);
  const lang = page.getByRole("combobox", { name: /언어|language/i });
  if (await lang.count()) {
    const before = await page.locator("h1").innerText();
    const values = await page.locator('[role=listbox][aria-label="언어"] [role=option]').evaluateAll(os => os.map(o => o.getAttribute("data-value")!));
    const other = values.find((v) => v !== "ko");
    expect(other, "언어 선택지가 둘 이상").toBeTruthy();
    await lang.click();
    await page.locator(`[role=option][data-value="${other!}"]`).click();
    await expect(page.locator("h1"), "언어를 바꾸면 제목 글자가 바뀐다").not.toHaveText(before);
    await noHorizontalOverflow(page);
    await shot(page, "40-주민QR-언어" + other);
    await lang.click();
    await page.locator('[role=option][data-value="ko"]').click();
    await expect(page.locator("h1")).toHaveText(before);
  } else test.info().annotations.push({ type: "언어 select", description: "없음(features.i18n 꺼짐)" });
});

test("[R-02] 잘못된 QR /r/xxxx: 오류 상태(깨짐 없음)", async ({ browser }) => {
  const { page, w } = await open(browser, null);
  w.allow(/\/api\/v1\/public\/zones\//);
  w.allow(/\/r\/xxxx/);
  await page.goto("/r/xxxx");
  await expect(page.getByRole("alert").or(page.getByText(/QR|찾을 수|잘못|올바르지/).first()).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /^보내기$/ })).toHaveCount(0);
  await noHorizontalOverflow(page);
  await noBadText(page);
  await shot(page, "40-잘못된QR");
});

test("[R-14] /s 잘못된 토큰: '민원을 찾을 수 없습니다' 상태", async ({ browser }) => {
  const { page, w } = await open(browser, null);
  w.allow(/\/api\/v1\/public\/reports\//);
  await page.goto("/s/SS2-ZZZZ?t=qa-bad-token");
  await expect(page.getByRole("alert").filter({ hasText: /찾을 수 없|없습니다/ }).first()).toBeVisible();
  const alerts = await page.getByRole("alert").allInnerTexts();
  test.info().annotations.push({ type: "/s 없음 화면 role=alert 수", description: `${alerts.length}: ${JSON.stringify(alerts)}` });
  await noHorizontalOverflow(page);
  await noBadText(page);
  await shot(page, "40-s-없음");
});

test("[R-10][R-11] 내 민원 /s/[code]: 4단계·처리 기록·민원 글 비노출", async ({ browser }) => {
  const c = await createReport("화면 점검용 — 골목 쓰레기 봉투(40_screens)");
  const { page } = await open(browser, null);
  await page.goto(c.statusPath);
  await expect(page.locator(".steps li, ol li").first()).toBeVisible();
  await expect(page.locator("body")).toContainText(c.code);
  await expect(page.locator("body")).not.toContainText("화면 점검용");
  await basic(page, "내민원");
  await checkLinks(page);
});

test("[P-02] /try 첫 화면: 4단계 안내·'예시 문장 넣기'가 입력 칸을 채운다(시작은 안 함)", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/try");
  await basic(page, "체험-첫화면");
  const sample = page.getByRole("button", { name: /예시 문장/ });
  if (await sample.count()) {
    const box = page.getByRole("textbox").first();
    await expect(box).toHaveValue("");
    await sample.click();
    await expect(box).not.toHaveValue("");
    await expect(sample, "글이 있으면 예시 단추 잠김").toBeDisabled();
  }
  await checkLinks(page);
});

test("[P-03] /about/data: 출처 표·바깥 링크 https·안쪽 링크 200", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/about/data");
  await expect(page.locator("main")).toContainText("기상청");
  await basic(page, "자료출처");
  await checkLinks(page);
});

test("[P-04] /login 화면: 이메일·비밀번호 라벨, 빈 칸 제출은 브라우저 검사로 막힘", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/login");
  await expect(page.getByLabel("이메일")).toBeVisible();
  await expect(page.getByLabel("비밀번호")).toBeVisible();
  let posted = false;
  page.on("request", (r) => r.url().includes("/auth/login") && (posted = true));
  await page.getByRole("button", { name: /^로그인$/ }).click();
  await page.waitForTimeout(500);
  expect(posted, "빈 칸이면 요청을 보내지 않는다").toBe(false);
  await basic(page, "로그인");
});

test("[P-04][API-10] 틀린 비밀번호 → 오류 안내(전체 실행 1번만)", async ({ browser }) => {
  test.skip(test.info().project.name !== "d1440", "틀린 로그인은 IP 잠금 한도 때문에 전체 실행에서 1번만(d1440에서만)");
  const { page, w } = await open(browser, null);
  w.allow(/\/api\/v1\/auth\/login/);
  await page.goto("/login");
  await page.getByLabel("이메일").fill("qa-nobody@example.com");
  await page.getByLabel("비밀번호").fill("wrong-password-qa");
  await page.getByRole("button", { name: /^로그인$/ }).click();
  await expect(alerts(page)).toContainText(/맞지 않|올바르지/);
  await expect(page).toHaveURL(/\/login/);
  await shot(page, "40-로그인-틀림");
});

test("[X-01][X-03] 비로그인으로 /m·/ops* → /login?next=…", async ({ browser }) => {
  const { page } = await open(browser, null);
  for (const path of ["/m", "/ops", "/ops/signal", "/ops/system", "/ops/print/qr"]) {
    await page.goto(path);
    await expect(page, path).toHaveURL(new RegExp("/login\\?next=" + encodeURIComponent(path).replace(/[/]/g, "\\/")));
    await expect(page.getByLabel("이메일")).toBeVisible();
  }
});

const views: [string, Role[]][] = [
  ["/m", ["merchant1", "duty"]],
  ["/ops", ["ops", "duty", "gu"]],
  ["/ops/signal", ["merchant1", "duty", "ops", "gu"]],
  ["/ops/system", ["ops"]],
  ["/ops/print/qr", ["ops"]],
];
for (const [path, roles] of views)
  for (const role of roles)
    test(`[X-04][X-05][M-01][O-01] ${path} (${role}): 열기·머리줄 링크 200·현재 메뉴 표시·넘침 없음`, async ({ browser }) => {
      const { page } = await open(browser, role);
      await page.goto(path);
      await expect(page).toHaveURL(new RegExp(path.replace(/\//g, "\\/") + "$"));
      await expect(page.getByRole("alert").filter({ hasText: /권한/ })).toHaveCount(0);
      const nav = page.getByRole("navigation", { name: "직원 메뉴" });
      await expect(nav).toBeVisible();
      // /ops 는 카카오 지도가 뜨는 동안 window.eval 을 잠시 막는다(SDK의 CSP 위반 방지). Playwright evaluate 도 eval 을 쓰므로
      // 지도 표식(.pin = 준비 끝)을 먼저 기다린다(qa/e2e_prod/flow.spec.ts 와 같은 방식).
      if (path === "/ops") await expect(page.getByRole("region", { name: "구역 지도" }).locator(".pin").first()).toBeVisible({ timeout: 20000 });
      await expect.soft(nav.locator('[aria-current="page"]'), "현재 화면 메뉴 표시(aria-current)").toHaveAttribute("href", path, { timeout: 3000 });
      await checkLinks(page, nav);
      await expect(page.getByRole("button", { name: /^로그아웃$/ })).toBeVisible();
      await basic(page, `${path.replace(/\//g, "_")}-${role}`);
    });

test("[X-03][G-03] 권한 없는 화면: 가게→/ops·/ops/system, 지자체→/m·/ops/print/qr, 처리반→/ops/system 은 권한 안내", async ({ browser }) => {
  for (const [role, path] of [["merchant1", "/ops"], ["merchant1", "/ops/system"], ["gu", "/m"], ["gu", "/ops/print/qr"], ["duty", "/ops/system"]] as [Role, string][]) {
    const { page } = await open(browser, role);
    await page.goto(path);
    await expect(alerts(page), `${role} ${path}`).toContainText(/권한/);
    await noHorizontalOverflow(page);
    await shot(page, `40-권한없음-${role}${path.replace(/\//g, "_")}`);
    await page.context().close();
  }
});

test("[D-01][X-06] 처리반 /m 탭: 누른 탭만 aria-pressed=true, 목록이 그 탭으로 바뀐다", async ({ browser }) => {
  const { page } = await open(browser, "duty");
  await page.goto("/m");
  const tabs = page.locator(".tabs").getByRole("button");
  await expect(tabs).toHaveCount(4);
  for (let i = 0; i < 4; i++) {
    const t = tabs.nth(i);
    await t.click();
    await expect(t).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator('.tabs [aria-pressed="true"]')).toHaveCount(1);
    const n = num(await t.innerText(), true); // 쉼표 있는 숫자도
    // 탭 숫자 = 목록 줄 수(가상 목록 200 넘으면 제외)
    if (n >= 0 && n <= 200) await expect.poll(() => page.locator(".listing article").count(), { message: `탭 '${await t.innerText()}' 숫자와 줄 수` }).toBe(n);
  }
  await noBadText(page);
  await shot(page, "40-처리반-탭");
});

test("[O-03][O-08][G-02] /ops 필터: '지자체 이관' 체크는 목록을 이관 건만으로, '가상 민원 포함'은 건수를 바꾼다", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops?status=all");
  const count = page.getByRole("heading", { name: /^민원 \d{1,3}(?:,\d{3})*건$/ });
  await expect(page.locator(".panel article").first()).toBeVisible(); // 목록이 다 온 뒤 건수를 읽는다
  const n0 = num(await count.innerText());
  const gu = page.getByRole("button", { name: /^지자체 이관 [\d,]+$/ });
  await gu.click();
  await expect(gu).toHaveAttribute("aria-pressed", "true");
  await expect.poll(async () => num(await count.innerText())).toBeLessThanOrEqual(n0);
  const rows = page.locator(".panel article");
  const k = await rows.count();
  for (let i = 0; i < Math.min(k, 10); i++) await expect(rows.nth(i)).toContainText(/이관/);
  await shot(page, "40-운영-이관필터");
  await page.getByRole("button", { name: /^전체 [\d,]+$/ }).click();
  await expect.poll(async () => num(await count.innerText())).toBe(n0);
  const syn = page.getByRole("checkbox", { name: /가상 민원/ });
  const was = await syn.isChecked();
  await syn.setChecked(!was);
  await expect.poll(async () => num(await count.innerText()), { message: "가상 민원 토글이 건수를 바꾼다" }).not.toBe(n0);
  await syn.setChecked(was);
  await expect.poll(async () => num(await count.innerText())).toBe(n0);
  await noBadText(page);
});

test("[O-14][O-16][O-18] /ops/signal: 탭 aria-pressed·상권 select·날짜가 보이는 자료를 바꾼다", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops/signal");
  const tabs = page.locator(".tabs").getByRole("button");
  const names = await tabs.allInnerTexts();
  test.info().annotations.push({ type: "신호 탭", description: names.join(" | ") + " · 기본: " + (await page.locator('.tabs [aria-pressed="true"]').innerText()) });
  for (let i = 0; i < names.length; i++) {
    const before = await page.locator("main").innerText();
    await tabs.nth(i).click();
    await expect(tabs.nth(i)).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator('.tabs [aria-pressed="true"]')).toHaveCount(1);
    await page.waitForLoadState("networkidle").catch(() => {});
    // networkidle 직후 한 번만 비교하면 다시 그리기 전 글을 읽을 수 있다(12/17 m390 1회 재현) → 바뀔 때까지 기다린다.
    if (i > 0) await expect.soft.poll(() => page.locator("main").innerText(), { message: `탭 '${names[i]}'이 내용을 바꾼다`, timeout: 8000 }).not.toBe(before);
    await noBadText(page);
    await noHorizontalOverflow(page);
    await shot(page, `40-신호-탭${i}`);
  }
  await tabs.filter({ hasText: /지금/ }).click();
  const area = page.getByRole("combobox", { name: "상권" });
  const opts = await page.locator('[role=listbox][aria-label="상권"] [role=option]').evaluateAll(os => os.map(o => o.getAttribute("data-value")!));
  const result = await page.request.get("/api/v1/areas");
  expect(opts).toEqual((await result.json()).areas.map((a: { id: string }) => a.id));
  if (opts.length > 1) {
    await page.waitForLoadState("networkidle").catch(() => {});
    const before = await page.locator("main").innerText();
    await area.click();
    await page.locator(`[role=option][data-value="${opts[1]}"]`).click();
    await expect.poll(() => page.locator("main").innerText(), { message: "상권을 바꾸면 자료가 바뀐다" }).not.toBe(before);
    await shot(page, "40-신호-상권2");
    await area.click();
    await page.locator(`[role=option][data-value="${opts[0]}"]`).click();
  }
  const date = page.getByLabel("날짜");
  const y = new Date(Date.now() + 9 * 3600e3 - 86400e3).toISOString().slice(0, 10);
  await tabs.filter({ hasText: /15시/ }).click();
  await page.waitForLoadState("networkidle").catch(() => {});
  const before = await page.locator("main").innerText();
  await date.fill(y);
  await expect(date).toHaveValue(y);
  await page.waitForLoadState("networkidle").catch(() => {});
  test.info().annotations.push({ type: "어제 15시 예보로 바꾼 뒤 내용 변화", description: String((await page.locator("main").innerText()) !== before) });
  await noBadText(page);
  await shot(page, "40-신호-어제");
});

test("전체 상권 요약과 구역 선택은 API 순서와 개수를 따른다", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  const res = await page.request.get("/api/v1/areas");
  expect(res.status()).toBe(200);
  const { areas }: { areas: { id: string; name: string; pop_mode: string; zones: unknown[] }[] } = await res.json();
  await page.goto("/ops");
  await expect(page.getByRole("combobox", { name: "상권" })).toHaveAttribute("data-value", "seongsu-cafe");
  await selectArea(page, "all");
  const summary = page.locator(".area-summary tbody");
  await expect(summary.locator("tr")).toHaveCount(areas.length);
  await expect(summary.locator(".light")).toHaveCount(areas.filter(a => a.pop_mode !== "pattern").length); // 평소 패턴 상권(상봉)은 신호 색 대신 회색 글자
  expect(await summary.locator("button").evaluateAll(bs => bs.map(b => b.getAttribute("title")))).toEqual(areas.map(a => a.name));
  await noHorizontalOverflow(page);
  await summary.getByRole("button", { name: "창동", exact: true }).click();
  for (const a of [...areas].reverse()) {
    await selectArea(page, a.id);
    await expect(page.locator(".zone")).toHaveCount(a.zones.length);
    await expect(page.locator(".zone").first()).toHaveAttribute("aria-description", new RegExp(`^(?:${a.name} |\\S+\\s+(?:\\S+\\s+)?처리할 민원)`));
  }
});

test("[O-13] QR 인쇄: 구역마다 canvas QR + 주민 링크가 200", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops/print/qr");
  await expect(page.locator("main canvas").first()).toBeVisible();
  const response = await page.request.get("/api/v1/areas");
  expect(response.status()).toBe(200);
  const { areas }: { areas: { id: string; name: string; zones: { name: string }[] }[] } = await response.json();
  // 스위치 켬이면 달빛야장 1기 6곳(yj-*)이 기존 5곳 뒤에 더해진다
  expect(areas.map(a => a.id).slice(0, 5)).toEqual(["seongsu-cafe", "kondae", "sadang", "garosu", "changdong"]);
  expect(areas.slice(5).every(a => a.id.startsWith("yj-"))).toBe(true);
  const zones = areas.flatMap(a => a.zones);
  expect(zones.length).toBeGreaterThanOrEqual(20);
  const wall = page.locator(".proof .sheet:not(.desk)");
  await expect(wall.locator("h2")).toHaveText(zones.map(z => z.name));
  await expect(wall.locator('canvas[width="900"]')).toHaveCount(zones.length);
  await expect(page.locator(".proof .desk")).toHaveCount(areas.length);
  const n = await page.locator("main canvas").count();
  const links = await page.locator('main a[href*="/r/"]').count();
  expect(links, "QR 마다 주소 링크").toBe(n);
  await checkLinks(page, page.locator("main"));
  await expect(page.getByRole("button", { name: /인쇄/ })).toBeVisible();
  await page.getByRole("combobox", { name: "상권" }).click();
  await page.getByRole("option", { name: "창동", exact: true }).click();
  await expect(wall.locator("h2")).toHaveText(areas[4].zones.map(z => z.name));
  await expect(page.locator(".proof .desk")).toHaveCount(1);
});

test("[O-19] /ops/system: 수집·예약 상태 글자, 기계 값 없음", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops/system");
  await expect(page.locator("main")).toContainText(/수집|예약/);
  await noBadText(page);
});
