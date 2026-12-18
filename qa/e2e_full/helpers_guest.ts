import { expect, test as base, type Page, type Request } from "@playwright/test";
import { join } from "node:path";

export const roles = {
  merchant: { name: "상생지원단", home: "/m", guide: "맡은 가게의 민원을 확인하고 회신을 승인·지자체 이관해요." },
  duty: { name: "상생지원단", home: "/m", guide: "맡은 가게의 민원을 확인하고 회신을 승인·지자체 이관해요." },
  ops: { name: "운영", home: "/ops", guide: "상생지원단 일 전부에 근무표·시연 관리·지자체 이관 목록까지 봐요." },
  gu: { name: "지자체", home: "/ops", guide: "24시간 안에 회신이 없는 민원을 넘겨받아요." },
} as const;
export type Role = keyof typeof roles;
export const guestPath = "/api/v1/auth/guest";
const logoutPath = "/api/v1/auth/logout";
const uuid = /[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}/i;
const internal = /SS2-|(?:SS|KD|SD|GR|CD)[1-9]-[0-9A-Z]{4}|demo_|read_only|\brole\b|\/(?:r|s)\/\S+/i;

export const test = base.extend<{ auth: string[] }>({
  auth: [async ({ page, baseURL }, use, info) => {
    const target = new URL(baseURL!);
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(target.hostname);
    // 기본 전체 시험 설정이나 CLI 필터로도 원격 역할 순회를 시작하지 않는다.
    test.skip(!local && (info.project.name !== "d1440" || !info.title.includes("@guest-smoke")), "원격은 한 세션만");
    const auth: string[] = [], writes: string[] = [], http: number[] = [];
    let consoleErrors = 0, pageErrors = 0, blocked = 0;
    let remoteLogin = false;
    const allowed = (req: Request) => {
      const { origin, pathname } = new URL(req.url());
      return req.method() === "POST" && origin === target.origin &&
        (pathname === guestPath || (local && pathname === logoutPath));
    };
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (allowed(req)) auth.push(path);
      else if (req.method() !== "GET") writes.push(req.method());
    });
    // 관측만으로는 늦다. 다른 메서드와 신고자용 주소는 전송 전에 차단한다.
    await page.context().route("**/*", (route) => {
      const req = route.request();
      if (/^\/(r|s)\//.test(new URL(req.url()).pathname)) {
        blocked++;
        return route.abort();
      }
      if (req.method() === "GET") return route.continue();
      if (!allowed(req)) return route.abort();
      if (remoteLogin) {
        blocked++;
        return route.abort();
      }
      remoteLogin = !local;
      return route.continue();
    });
    page.on("console", (m) => {
      // 쿠키가 없을 때 /me 401은 직원 화면의 정상 흐름(로그인으로 이동)이다.
      if (m.type() === "error" && !/401/.test(m.text())) consoleErrors++;
    });
    page.on("pageerror", () => { pageErrors++; });
    page.on("response", (r) => {
      if (r.status() < 400) return;
      if (r.status() !== 401 || new URL(r.url()).pathname !== "/api/v1/me") http.push(r.status());
      if (new URL(r.url()).pathname === "/api/v1/me")
        info.annotations.push({ type: "me", description: String(r.status()) });
    });
    await use(auth);
    const counts = { auth, writes: writes.length, consoleErrors, pageErrors, blocked, http: http.length };
    info.annotations.push({ type: "guest", description: JSON.stringify(counts) });
    expect.soft(writes, "쓰기 요청").toEqual([]);
    expect.soft(consoleErrors, "콘솔 오류").toBe(0);
    expect.soft(pageErrors, "페이지 오류").toBe(0);
    expect.soft(blocked, "민원인 주소 접근 또는 원격 중복 인증").toBe(0);
    expect.soft(http, "HTTP 오류").toEqual([]);
  }, { auto: true }],
});

export function bar(page: Page) {
  return page.getByRole("complementary", { name: "둘러보기" });
}

export async function checkScreen(page: Page, label: string) {
  await page.evaluate(() => document.fonts.ready.then(() => true));
  const text = await page.locator("body").innerText();
  const labels = await page.locator("[aria-label]:visible, [title]:visible, textarea:visible, input:visible").evaluateAll((elements) =>
    elements.flatMap((el) => [el.getAttribute("aria-label"), el.getAttribute("title"),
      el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement ? el.value : null]).join("\n"));
  // 실패 로그에 신고 본문이나 식별자를 남기지 않는다.
  expect.soft(text.trim().length, `${label} 빈 화면`).toBeGreaterThan(0);
  const shown = `${text}\n${labels}`;
  expect.soft(uuid.test(shown), `${label} UUID`).toBe(false);
  expect.soft(internal.test(shown), `${label} 내부 표기`).toBe(false);
  expect.soft(await page.locator(".problem").count(), `${label} 오류 안내`).toBe(0);
  const personal = await page.locator("a[href]").evaluateAll((links) =>
    links.some((a) => /^\/(r|s)\//.test((a as HTMLAnchorElement).pathname)));
  expect.soft(personal, `${label} 민원인 링크`).toBe(false);
  expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${label} 가로 넘침`).toBeLessThanOrEqual(1);
  // 메뉴·역할 카드·체험 단계 안에서만 측정한다. 알림 팝업과 배경의 의도된 겹침은 제외한다.
  const layout = await page.evaluate(() => {
    const selector = location.pathname === "/guest"
      ? "main button, main a"
      : ".guest-bar button, .guest-bar a, nav a, .tabs button, .journey li";
    const controls = Array.from(document.querySelectorAll<HTMLElement>(selector)).filter((el) => el.offsetWidth);
    const range = document.createRange();
    let split = 0, overlap = 0, clipped = 0;
    for (const [i, el] of controls.entries()) {
      const a = el.getBoundingClientRect();
      for (const other of controls.slice(i + 1)) {
        if (other.parentElement !== el.parentElement) continue;
        const b = other.getBoundingClientRect();
        if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
            Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) overlap++;
      }
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (!node.textContent?.trim()) continue;
        // 모바일 터치 영역(::after 44px)은 버튼보다 크므로 글자 자체의 경계를 잰다.
        range.selectNodeContents(node);
        const box = range.getBoundingClientRect();
        if (box.width && (box.left < a.left - 1 || box.right > a.right + 1 ||
            box.top < a.top - 1 || box.bottom > a.bottom + 1)) clipped++;
        for (const word of node.textContent.matchAll(/[가-힣]{2,}/g)) {
          range.setStart(node, word.index);
          range.setEnd(node, word.index + word[0].length);
          const rects = range.getClientRects();
          if (rects.length > 1 && rects[rects.length - 1].top >= rects[0].bottom - 1) split++;
        }
      }
    }
    return { split, overlap, clipped };
  });
  expect.soft(layout, `${label} 낱말 끊김·버튼 겹침·잘림`).toEqual({ split: 0, overlap: 0, clipped: 0 });
  if (process.env.SHOTS_DIR) {
    const width = page.viewportSize()!.width;
    const fullPage = !(await page.locator("dialog[open]").count());
    if (fullPage) await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    await page.screenshot({ path: join(process.env.SHOTS_DIR, `${width}-${label}.png`), fullPage, scale: "css", animations: "disabled" });
  }
}

export async function asGuest(page: Page, role: Role, action: () => Promise<unknown>) {
  // location.replace 직후에는 이전 문서의 응답 본문이 사라진다. 새 문서의 /me로 쿠키를 확인한다.
  const [login, me] = await Promise.all([
    page.waitForResponse(`**${guestPath}`),
    page.waitForResponse("**/api/v1/me"),
    action(),
  ]);
  expect(login.request().method()).toBe("POST");
  // 기존 ops 전용 화면은 본문이 없다. 실패로 기록하되 실제 역할이 맞으면 나머지 화면도 검사한다.
  expect.soft(login.request().postDataJSON(), "역할만 담은 게스트 인증 본문").toEqual({ role });
  expect(login.status()).toBe(200);
  expect(me.status()).toBe(200);
  const data = await me.json();
  expect([data.role, data.read_only], "선택한 역할의 보기 전용 세션").toEqual([role, true]);
  await expect(page).toHaveURL(roles[role].home);
  await expect(bar(page)).toContainText("보기 전용");
}
