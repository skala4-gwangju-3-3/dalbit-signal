import { test, expect, request as pwRequest, type Locator, type Page } from "@playwright/test";
import { join } from "node:path";
import { env, STATE, type Role } from "./paths";
// ui 작업자 도우미: 화면 글자 검사, 같은 사이트 링크 확인, 포커스 표시, 대화 상자 공통 검사, 새 로그인 세션.

/** 화면에 기계 값(NaN·undefined·Infinity·null)이 새어 나오지 않았는지. */
export async function noBadText(p: Page) {
  const text = await p.locator("body").innerText();
  const hit = text.match(/.{0,30}\b(NaN|undefined|Infinity|null)\b.{0,30}/);
  expect.soft(hit?.[0] ?? null, `기계 값 글자 ${p.url()}`).toBeNull();
}

/** 보이는 같은 사이트 링크가 200 계열(404·5xx 아님)인지. 바깥 링크는 https 주소인지만 본다. */
export async function checkLinks(p: Page, scope: Locator = p.locator("body")) {
  const hrefs = await scope.locator("a[href]:visible").evaluateAll((as) => as.map((a) => (a as HTMLAnchorElement).href));
  const origin = new URL(p.url()).origin;
  const seen = new Set<string>();
  for (const h of hrefs) {
    if (seen.has(h) || h.startsWith("tel:") || h.startsWith("mailto:")) continue;
    seen.add(h);
    if (!h.startsWith(origin)) {
      expect.soft(h, "바깥 링크는 https").toMatch(/^https:\/\//);
      continue;
    }
    const r = await p.request.get(h, { maxRedirects: 5 });
    expect.soft(r.status(), `링크 ${h}`).toBeLessThan(400);
  }
  return [...seen];
}

/** 지금 포커스된 요소에 보이는 포커스 표시가 있는지(outline 또는 box-shadow). */
export async function focusVisible(p: Page, what = "") {
  const s = await p.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    if (!el || el === document.body) return { ok: false, desc: "body" };
    const st = getComputedStyle(el);
    const outline = st.outlineStyle !== "none" && parseFloat(st.outlineWidth) > 0;
    const shadow = st.boxShadow && st.boxShadow !== "none";
    return { ok: !!(outline || shadow), desc: `${el.tagName}.${el.className} "${(el.innerText || "").slice(0, 20)}" outline=${st.outlineStyle} ${st.outlineWidth} shadow=${st.boxShadow}` };
  });
  expect.soft(s.ok, `포커스 표시 없음 ${what}: ${s.desc}`).toBe(true);
}

/** Tab 을 눌러 조건에 맞는 요소에 포커스가 올 때까지(최대 n번). 찾으면 true. */
export async function tabTo(p: Page, match: (el: { tag: string; text: string; label: string }) => boolean, n = 60, back = false) {
  for (let i = 0; i < n; i++) {
    await p.keyboard.press(back ? "Shift+Tab" : "Tab");
    const el = await p.evaluate(() => {
      const a = document.activeElement as HTMLElement | null;
      return { tag: a?.tagName ?? "", text: (a?.innerText ?? "").trim(), label: a?.getAttribute("aria-label") ?? (a as HTMLInputElement)?.labels?.[0]?.innerText ?? "" };
    });
    if (match(el)) return true;
  }
  return false;
}

/**
 * 대화 상자 공통 검사(X-06): 열기 → role=dialog·접근 가능한 이름 → 포커스 갇힘(Tab 12번) → Esc 닫힘 → 연 단추로 포커스 복귀
 * → 다시 열기 → 바깥(배경) 클릭 결과 기록 → '닫기' 단추로 닫힘 → 포커스 복귀.
 * 확인·승인 같은 실행 단추는 누르지 않는다.
 */
export async function dialogChecks(p: Page, opener: Locator, name: RegExp) {
  await opener.click();
  const dlg = p.getByRole("dialog", { name });
  await expect(dlg, "role=dialog + 접근 가능한 이름").toBeVisible();
  // 포커스 갇힘
  const escaped: string[] = [];
  for (let i = 0; i < 12; i++) {
    await p.keyboard.press("Tab");
    // 네이티브 showModal: 마지막 요소 다음 Tab 은 브라우저 UI 로 나간다(activeElement=body). 뒤쪽 페이지 요소에 포커스가 가면 실패.
    const inside = await p.evaluate(() => document.activeElement === document.body || !!document.activeElement?.closest("dialog[open]"));
    if (!inside) escaped.push(await p.evaluate(() => `${document.activeElement?.tagName} ${(document.activeElement as HTMLElement)?.innerText?.slice(0, 20)}`));
  }
  expect.soft(escaped, "열린 동안 포커스가 대화 상자 밖으로 나감").toEqual([]);
  // Esc 닫힘 + 포커스 복귀
  await p.keyboard.press("Escape");
  await expect(dlg, "Esc 로 닫힘").toHaveCount(0);
  await expect.soft(opener, "Esc 뒤 연 단추로 포커스 복귀").toBeFocused();
  // 다시 열림
  await opener.click();
  await expect(dlg, "다시 열림").toBeVisible();
  // 배경 클릭: 코드(ui/index.tsx Dialog)는 배경 클릭 닫기를 의도하지 않는다 → 열린 채로 남고 화면이 깨지지 않아야 한다
  const box = await dlg.boundingBox();
  const vp = p.viewportSize()!;
  const bx = box && box.x > 12 ? 4 : vp.width - 4;
  await p.mouse.click(bx, vp.height - 4);
  const afterBackdrop = await dlg.count();
  test.info().annotations.push({ type: `배경 클릭 뒤 대화 상자(${name})`, description: afterBackdrop ? "열린 채(의도대로)" : "닫힘" });
  if (!afterBackdrop) await opener.click();
  // 닫기 단추
  await dlg.getByRole("button", { name: /^닫기$/ }).click();
  await expect(dlg, "닫기 단추로 닫힘").toHaveCount(0);
  await expect.soft(opener, "닫기 뒤 연 단추로 포커스 복귀").toBeFocused();
}

/** 공유 세션을 건드리지 않도록 새로 로그인한 쿠키 상태(로그아웃 시험용). 비밀번호는 파일에서 읽고 찍지 않는다. */
export async function freshLogin(role: Role) {
  const demo = env("demo_accounts.env");
  const ctx = await pwRequest.newContext({ baseURL: test.info().project.use.baseURL });
  const r = await ctx.post("/api/v1/auth/login", {
    headers: { "X-Requested-With": "dalbit-web" },
    data: { email: demo["DEMO_EMAIL_" + role], password: demo["DEMO_PASSWORD_" + role] },
  });
  expect(r.status(), "새 로그인").toBe(200);
  const state = await ctx.storageState();
  await ctx.dispose();
  return state;
}

export const statePath = (role: Role) => join(STATE, role + ".json");
export const code = (s: string) => s.match(/[A-Z0-9]{2,4}-[A-Z0-9]{4}/)?.[0] ?? "";
/** Next.js 경로 안내(__next-route-announcer__, 빈 role=alert)를 뺀 실제 오류 알림. */
export const alerts = (p: Page) => p.locator('[role="alert"]:not(#__next-route-announcer__)');
export const RECEIPT = /^[A-Z0-9]{2,4}-[A-Z0-9]{4}$/;
