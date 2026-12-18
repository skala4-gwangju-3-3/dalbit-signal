import { test, expect, type Browser, type Page } from "@playwright/test";
import { readFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { STATE } from "./global-setup";
// 운영 주소 종단 시험: 시민 신고 → AI 판정 → 가게 열람·조치 → 당번 초안·승인 → 신고자 회신,
// 운영 화면(신호등 지도), 신호·예보, 자료 출처. 모든 화면 콘솔 오류 0.
const SHOTS = join(__dirname, "..", "..", ".qa-state", "e2e_prod", "screens");
mkdirSync(SHOTS, { recursive: true });
const errors: string[] = [];
const button = (p: Page, name: string) => p.getByRole("button", { name, exact: true });
async function open(browser: Browser, role: string | null, tag: string) {
  const ctx = await browser.newContext({
    ...test.info().project.use,
    storageState: role ? join(STATE, role + ".json") : undefined,
  });
  const page = await ctx.newPage();
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(`[${tag}] ${m.text()} @ ${page.url()}`);
  });
  page.on("pageerror", (e) => errors.push(`[${tag}] pageerror ${e.message} @ ${page.url()}`));
  // 강제 CSP 위반도 오류로 센다(콘솔에 안 찍히는 경우까지)
  await page.exposeFunction("__cspViolation", (d: string) => errors.push(`[${tag}] CSP ${d} @ ${page.url()}`));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) =>
      (window as unknown as { __cspViolation: (d: string) => void }).__cspViolation(`${e.effectiveDirective} ${e.blockedURI}`),
    );
  });
  return page;
}
async function shot(p: Page, name: string) {
  await p.screenshot({ path: join(SHOTS, `${test.info().project.name}-${name}.png`), fullPage: true });
}
async function noHorizontalOverflow(p: Page) {
  const [sw, cw] = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  expect(sw, "가로 넘침").toBeLessThanOrEqual(cw);
}
test.beforeEach(() => {
  errors.length = 0;
});
test.afterEach(() => {
  expect(errors, "콘솔 오류 0").toEqual([]);
});

test("시연 흐름: 민원 → AI → 가게 → 상생지원단 회신 → 내 민원", async ({ browser }) => {
  const qr = readFileSync(join(STATE, "qr.txt"), "utf8").trim();
  const stamp = new Date(Date.now() + 9 * 3600e3).toISOString().slice(11, 19); // KST
  const text = `[종단시험 ${stamp}] 가게 앞 골목에 쓰레기 봉투가 잔뜩 쌓여서 냄새가 나요. 치워 주세요.`;

  // 1) 시민: QR → 글 → 접수증(3초 안)
  const citizen = await open(browser, null, "시민");
  await citizen.goto("/r/" + qr);
  await expect(citizen.locator("main")).toContainText("성수");
  await noHorizontalOverflow(citizen);
  await shot(citizen, "01-민원화면");
  await citizen.getByRole("textbox").fill(text);
  const t0 = Date.now();
  await button(citizen, "보내기").click();
  const heading = citizen.locator(".receipt-code").filter({ hasText: /^[A-Z0-9]{2,4}-[A-Z0-9]{4}$/ });
  await expect(heading).toBeVisible({ timeout: 3000 });
  const receiptMs = Date.now() - t0;
  const code = (await heading.innerText()).trim();
  test.info().annotations.push({ type: "접수증 ms", description: String(receiptMs) }, { type: "민원 번호", description: code });
  await shot(citizen, "02-접수증");
  await citizen.getByRole("link", { name: "내 민원 보기" }).click();
  await expect(citizen.locator(".steps li")).toHaveCount(4);
  await expect(citizen.locator("body")).not.toContainText("쓰레기 봉투가 잔뜩");
  await shot(citizen, "03-내민원-접수");

  // 2) 가게(merchant1): 10초 안에 목록에 뜨고 열람 → 조치 완료(정리함)
  const shop = await open(browser, "merchant1", "가게");
  await shop.goto("/m");
  const shopRow = shop.locator("article").filter({ hasText: code });
  await expect(shopRow).toBeVisible({ timeout: 10000 });
  await shopRow.getByRole("button", { name: "열람", exact: true }).click();
  await expect(shopRow.getByRole("button", { name: "조치 완료", exact: true })).toBeVisible();
  await shopRow.getByRole("button", { name: "조치 완료", exact: true }).click();
  const dialog = shop.getByRole("dialog");
  await expect(dialog).toContainText("어떻게 조치했나요?");
  await dialog.getByRole("button", { name: "정리함", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await noHorizontalOverflow(shop);
  await shot(shop, "04-가게-조치완료");

  // 3) 당번: AI 분류 확인 → 초안(3초 안) → 고쳐서 승인
  const duty = await open(browser, "duty", "상생지원단");
  await duty.goto("/m");
  await duty.getByRole("button", { name: /^회신 대기/ }).click();
  const dutyRow = duty.locator("article").filter({ hasText: code });
  await expect(dutyRow).toBeVisible({ timeout: 10000 });
  await dutyRow.locator(".record").click();
  const details = duty.locator(".details");
  await expect(details.getByRole("heading", { level: 2 })).toContainText(code);
  // AI 판정(Jev). 실패·한도면 '규칙 분류'가 남는다 → 그 경우 시험 실패로 본다(AI 판정 확인이 목적)
  await expect(details.locator(".report-heading .classification")).toContainText("AI 분류", { timeout: 15000 });
  await shot(duty, "05-상생지원단-AI판정");
  const t1 = Date.now();
  await details.getByRole("button", { name: "초안 만들기" }).click();
  const box = details.getByLabel("회신 글");
  await expect(box).not.toHaveValue("", { timeout: 6000 });
  test.info().annotations.push({ type: "초안 ms", description: String(Date.now() - t1) });
  const mark = `(종단시험 ${stamp} 확인)`;
  await box.fill((await box.inputValue()) + " " + mark);
  await details.getByRole("button", { name: "승인", exact: true }).click();
  const confirm = duty.getByRole("dialog");
  await expect(confirm).toContainText("이 글로 민원인에게 회신합니다");
  await confirm.getByRole("button", { name: "승인", exact: true }).click();
  await expect(confirm).toHaveCount(0);
  await expect(details.locator(".reply")).toContainText(mark);
  const t2 = Date.now();
  // 알림(Sonner) 움직임 200ms 이하(명세). 로딩 회전 제외
  const toast = duty.locator("[data-sonner-toast]").first();
  if (await toast.isVisible().catch(() => false)) {
    const maxMs = await toast.evaluate((el) =>
      Math.max(0, ...[el, ...el.querySelectorAll("*")].flatMap((n) => {
        const st = getComputedStyle(n);
        return [st.transitionDuration, st.animationIterationCount === "infinite" ? "0s" : st.animationDuration]
          .flatMap((v) => v.split(",").map((x) => parseFloat(x) * (x.trim().endsWith("ms") ? 1 : 1000)));
      })),
    );
    test.info().annotations.push({ type: "알림 움직임 최대 ms", description: String(maxMs) });
    expect(maxMs).toBeLessThanOrEqual(200);
  }
  await noHorizontalOverflow(duty);
  await shot(duty, "06-상생지원단-승인");

  // 4) 신고자: 5초 안 회신 도착, 평가
  await citizen.bringToFront();
  await expect(citizen.locator(".reply")).toContainText(mark, { timeout: 8000 });
  test.info().annotations.push({ type: "승인→민원인 ms", description: String(Date.now() - t2) });
  await expect(citizen.locator("[data-done=true]")).toHaveCount(4);
  await button(citizen, "5점").click();
  await expect(citizen.getByText("고맙습니다", { exact: true })).toBeVisible();
  await shot(citizen, "07-내민원-회신");
});

test("운영 화면: 목록·지표·신호등 지도(카카오 실제 타일)", async ({ browser }) => {
  const p = await open(browser, "ops", "운영");
  await p.goto("/ops");
  await expect(p.locator("article").first()).toBeVisible();
  await expect(p.locator("body")).not.toContainText(/Infinity|NaN|undefined/);
  const map = p.getByRole("region", { name: "구역 지도" });
  await expect(map).toBeVisible({ timeout: 15000 });
  // 지도 로딩 중에는 앱이 window.eval 을 잠시 막는다(카카오 SDK의 구형 IE 검사가 CSP 위반을 내지 않게).
  // Playwright evaluate 도 eval 을 쓰므로, 표식(.pin = 준비 끝)을 먼저 기다린 뒤 evaluate 한다.
  await expect(map.locator(".pin").first()).toBeVisible({ timeout: 20000 });
  await expect(map.locator('img[src*="daumcdn"], img[src*="kakao"]').first()).toBeVisible({ timeout: 20000 });
  // 카카오 SDK가 그린 타일 이미지(daumcdn)가 실제로 받아져야 한다
  await expect
    .poll(
      () =>
        map.evaluate((el) =>
          [...el.querySelectorAll("img")].filter((i) => /mts\.(kakaocdn|daumcdn)\.net\/.*tile/.test(i.src) && i.complete && i.naturalWidth >= 256).length,
        ),
      { timeout: 20000 },
    )
    .toBeGreaterThanOrEqual(4); // 로고가 아니라 실제 지도 타일(256px) 4장 이상
  await expect(map.locator(".pin").first()).toBeVisible();
  // 구역 색 = 신호 색(카카오 기본 빨강 rgb(241,0,0)이 남으면 안 된다)
  await expect
    .poll(() => map.evaluate((el) => [...el.querySelectorAll("svg path")].filter((e) => getComputedStyle(e).fill === "rgb(241, 0, 0)").length))
    .toBe(0);
  // 늘 보이는 이름표끼리 겹침 0
  const overlaps = await map.evaluate((el) => {
    const r = [...el.querySelectorAll(".pin")].filter((e) => (e as HTMLElement).innerText.trim() && (e as HTMLElement).offsetParent).map((e) => e.getBoundingClientRect());
    let n = 0;
    for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++) if (r[i].left < r[j].right && r[j].left < r[i].right && r[i].top < r[j].bottom && r[j].top < r[i].bottom) n++;
    return n;
  });
  expect(overlaps, "지도 이름표 겹침").toBe(0);
  await noHorizontalOverflow(p);
  if (test.info().project.name === "d1440") {
    const [sh, ih] = await p.evaluate(() => [document.documentElement.scrollHeight, innerHeight]);
    expect(sh, "1440×789 세로 스크롤 없음(M7)").toBeLessThanOrEqual(ih);
  }
  await shot(p, "08-운영-지도");
});

test("신호·예보: 수집 시각·자료 기준 시각, 근거, 지금/15시 예보", async ({ browser }) => {
  const p = await open(browser, "ops", "운영");
  await p.goto("/ops/signal");
  const stamp = p.locator(".signal-info dl").filter({ hasText: /수집 \d\d:\d\d\s*서울시 자료 기준 \d\d:\d\d/ });
  await expect(stamp).toBeVisible();
  // 예보가 없는 날에도 첫 화면은 지금 신호를 보여 준다.
  await expect(p.locator(".cell").first()).toBeVisible();
  await button(p, "15시 예보").click();
  // 15시 예보: 그날 15시 전에는 아직 없다(덮어쓰지 않는 고정 예보). 있으면 칸, 없으면 빈 상태 안내
  await expect(p.locator(".cell").first().or(p.getByText("신호 자료가 없습니다"))).toBeVisible();
  await shot(p, "09-신호-15시예보");
  await button(p, "지금").click();
  const cell = p.locator(".cell").first();
  await expect(cell).toBeVisible();
  await cell.click();
  await expect(p.locator(".basis")).toBeVisible();
  // 날씨 근거에 자료 출처(서울시 실시간 / 기상청 단기예보 대체)가 붙는다
  await expect(p.locator(".basis")).toContainText(/서울시 실시간|기상청 단기예보/);
  await expect(stamp).toBeVisible();
  await noHorizontalOverflow(p);
  await shot(p, "10-신호-지금");
  // 어제 날짜의 15시 예보(있으면) — 날짜로 다시 보기
  const y = new Date(Date.now() + 9 * 3600e3 - 86400e3).toISOString().slice(0, 10);
  await button(p, "15시 예보").click();
  await p.getByLabel("날짜").fill(y);
  await expect(p.locator(".cell").first().or(p.getByText("신호 자료가 없습니다"))).toBeVisible();
  test.info().annotations.push({ type: "어제 15시 예보 칸", description: String(await p.locator(".cell").count()) });
  await shot(p, "11-신호-어제15시");
});

test("자료 출처: 실시간 수집 기간·출처 표기", async ({ browser }) => {
  const p = await open(browser, null, "공개");
  await p.goto("/about/data");
  const main = p.locator("main");
  await expect(main).toContainText("서울");
  await expect(main).toContainText("기상청");
  // 실시간 자료는 DB의 첫·마지막 수집 시각(M13)
  await expect(main).toContainText(/서울시 실시간 인구데이터[\s\S]{0,120}(?:어제 |\d+월 \d+일 )?\d\d:\d\d ~\s*(?:어제 |\d+월 \d+일 )?\d\d:\d\d/);
  await expect(main).toContainText(/서울시 실시간 도시데이터[\s\S]{0,120}\d\d:\d\d ~\s*(?:어제 |\d+월 \d+일 )?\d\d:\d\d/);
  // 기상청 단기예보: 서버가 3시간마다 모아 저장한 기간
  await expect(main).toContainText(/기상청 단기예보 조회서비스[\s\S]{0,120}(?:어제 |\d+월 \d+일 )?\d\d:\d\d ~\s*(?:어제 |\d+월 \d+일 )?\d\d:\d\d/);
  await noHorizontalOverflow(p);
  await shot(p, "12-자료출처");
});

test("지자체: 읽기 전용", async ({ browser }) => {
  const p = await open(browser, "gu", "지자체");
  await p.goto("/ops");
  await expect(p.locator("article").first()).toBeVisible();
  await expect(p.getByRole("button", { name: /^(열람|조치 완료|승인|숨기기)$/ })).toHaveCount(0);
  await shot(p, "13-지자체");
});

test("나머지 화면 콘솔 오류 0: 로그인·시스템·QR 인쇄·체험·가게", async ({ browser }) => {
  const pub = await open(browser, null, "공개");
  for (const url of ["/login", "/try"]) {
    await pub.goto(url);
    await expect(pub.locator("main")).toBeVisible();
    await noHorizontalOverflow(pub);
  }
  await pub.goto("/");
  await expect(pub).toHaveURL(/\/$/);
  await expect(pub.locator("h1")).toHaveText("달빛신호등");
  for (const path of ["/try", "/login", "/about/data"]) {
    await expect(pub.locator(`a[href="${path}"]`)).toBeVisible();
  }
  await noHorizontalOverflow(pub);
  await pub.goto("/ops");
  await expect(pub).toHaveURL(/\/login\?next=%2Fops/);
  const ops = await open(browser, "ops", "운영");
  await ops.goto("/ops/system");
  await expect(ops.locator("main")).toContainText(/수집|예약/);
  await noHorizontalOverflow(ops);
  await shot(ops, "14-시스템");
  await ops.goto("/ops/print/qr");
  await expect(ops.locator("main img, main canvas, main svg").first()).toBeVisible();
  await shot(ops, "15-QR인쇄");
  const shop = await open(browser, "merchant1", "가게");
  await shop.goto("/m");
  await expect(shop.locator("main h1")).toContainText("민원 처리");
  await noHorizontalOverflow(shop);
  await shop.goto("/ops");
  await expect(shop.locator("body")).toContainText(/권한|접근/);
});

// 시연 초기화(M12, 30초 안). 시험이 만든 신고를 보관 처리하고 합성 120건 + 시연 신고 2건만 남긴다 → 아침 시연판을 깨끗하게.
// 그 뒤 M5를 돈다(시험 신고와 묶인 회신이 시연 신고에 섞이지 않게 새 시연 신고로).
test("시연 초기화 30초 안(M12)", async ({ browser }) => {
  const p = await open(browser, "ops", "운영");
  await p.goto("/ops?status=all");
  await expect(p.locator("article").first()).toBeVisible();
  const t0 = Date.now();
  await p.locator(".more summary").click();
  await button(p, "시험 자료 초기화").click();
  const confirm = p.getByRole("dialog");
  await expect(confirm).toContainText("시험 자료를 처음 상태로");
  await confirm.getByRole("button", { name: "확인", exact: true }).click();
  const done = p.getByRole("status").filter({ hasText: /초기화 완료 \(\d{1,3}(?:,\d{3})*ms\)/ });
  await expect(done).toBeVisible({ timeout: 30000 });
  const ms = Date.now() - t0;
  test.info().annotations.push({ type: "초기화 ms(클릭→완료)", description: String(ms) }, { type: "서버 took", description: await done.innerText() });
  expect(ms).toBeLessThan(30000);
  await expect(p.locator("article").first()).toBeVisible();
  await shot(p, "18-시연초기화");
});

test("기한 추적 시연(M5): 시연 민원 한 건만 +20시간 → +24시간(이관) → 되돌리기", async ({ browser }) => {
  const p = await open(browser, "ops", "운영");
  await p.goto("/ops?status=all");
  const item = p.locator("article").filter({ has: p.locator(".record[data-demo]") }).first();
  await expect(item).toBeVisible();
  const code = (await item.locator(".record .code").first().innerText()).trim();
  const other = p.locator("article").filter({ hasNot: p.locator(".record[data-demo]") }).first();
  const otherCode = (await other.locator(".record .code").first().innerText()).trim();
  const otherBefore = await other.locator(".record").innerText();
  const record = p.locator("article").filter({ hasText: code });
  const mine = p.locator("dialog.drawer").filter({ hasText: code });
  const openTools = async () => {
    await record.locator(".record").click();
    await mine.locator(".time-tools summary").click();
  };
  await openTools();
  await mine.getByRole("button", { name: "+20시간", exact: true }).click();
  await expect(mine).toContainText("시간 이동 +20시간");
  await shot(p, "16-기한-20시간");
  await mine.getByRole("button", { name: "+24시간", exact: true }).click();
  // 인계된 건은 기본 목록에서 빠진다 → '자치구 인계' 걸러 보기를 켜서 확인
  const escalated = p.getByRole("button", { name: /^지자체 이관 [\d,]+$/ });
  await expect(mine.locator(".shift")).toContainText("시간 이동 +24시간");
  await mine.getByRole("button", { name: "닫기" }).click();
  await escalated.click();
  await openTools();
  await expect(mine).toContainText("지자체 이관", { timeout: 20000 });
  await expect(mine).toContainText("시간 이동 +24시간");
  await shot(p, "17-기한-이관");
  await mine.getByRole("button", { name: "되돌리기", exact: true }).click();
  await expect(mine.locator(".shift")).not.toContainText("시간 이동", { timeout: 15000 });
  await mine.getByRole("button", { name: "닫기" }).click();
  await p.getByRole("button", { name: /^전체 [\d,]+$/ }).click();
  await expect(record).toBeVisible({ timeout: 15000 });
  await expect(record).not.toContainText("지자체 이관");
  const otherNow = p.locator("article").filter({ hasText: otherCode }).locator(".record");
  // 다른 신고는 상태 라벨이 그대로(남은 시간 숫자는 시간이 흘러 바뀔 수 있어 상태 라벨만 비교)
  expect((await otherNow.innerText()).split("\n").slice(0, 3)).toEqual(otherBefore.split("\n").slice(0, 3));
  test.info().annotations.push({ type: "M5 시연 건", description: code });
});
