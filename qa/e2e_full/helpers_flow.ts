import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { QA_TAG, kstStamp, qrToken, staffApi, track } from "./helpers";
import type { Role } from "./paths";
// flow 작업자 도우미: 화면으로 신고 만들기(접수증 번호 track), 운영 화면 상권 맞추기, 가게 계정 고르기.

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export const btn = (p: Page, name: string | RegExp) =>
  p.getByRole("button", { name: typeof name === "string" ? new RegExp(`^\\s*${esc(name)}\\s*$`) : name });
export const CODE_RE = /^[A-Z0-9]{2,4}-[A-Z0-9]{4}$/;
export const note = (type: string, v: unknown) => test.info().annotations.push({ type, description: String(v) });
export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
/** 오늘 한국 날짜 YYYY-MM-DD (offsetDays 만큼 이동) */
export const kstDay = (offsetDays = 0) => new Date(Date.now() + 9 * 3600e3 + offsetDays * 86400e3).toISOString().slice(0, 10);

/** QR 구역(SS-2)의 상권 id */
export async function qrArea(api: APIRequestContext): Promise<string> {
  const r = await api.get(`/api/v1/public/zones/${qrToken()}`);
  expect(r.status()).toBe(200);
  return (await r.json()).area_id;
}

/** 주민 화면에서 글을 써서 보낸다. 접수증 번호를 읽어 track() 한다. 돌려주는 ms = 보내기→접수증 */
export async function submitViaUi(page: Page, body: string, token = qrToken()): Promise<{ code: string; ms: number; text: string }> {
  const text = `${QA_TAG} ${kstStamp()} ${body}`;
  await page.goto("/r/" + token);
  const box = page.getByRole("textbox").first();
  await expect(box).toBeVisible();
  await box.fill(text);
  const t0 = Date.now();
  await btn(page, /^보내기$/).click();
  const heading = page.locator(".receipt-code").filter({ hasText: CODE_RE });
  await expect(heading).toBeVisible({ timeout: 10000 });
  const ms = Date.now() - t0;
  const code = (await heading.innerText()).trim();
  track(code);
  return { code, ms, text };
}

/** 운영·자치구 /ops 에서 상권 고르기를 QR 구역 상권으로 맞춘다 */
export async function selectArea(page: Page, area: string) {
  const sel = page.getByRole("combobox", { name: "상권" });
  await expect(sel).toBeVisible();
  if ((await sel.getAttribute("data-value")) !== area) {
    await sel.click();
    await page.getByRole("listbox", { name: "상권" }).locator(`[role=option][data-value="${area}"]`).click();
  }
}

/** 이 신고가 배정된 가게 계정을 고른다(merchant1 → merchant2) */
export async function merchantFor(code: string): Promise<Role> {
  for (let i = 0; i < 10; i++) {
    for (const role of ["merchant1", "merchant2"] as const) {
      const api = await staffApi(role);
      const r = await api.get("/api/v1/reports?limit=200");
      const ok = r.ok() && (await r.json()).items.some((x: { public_code: string }) => x.public_code === code);
      await api.dispose();
      if (ok) return role;
    }
    await sleep(1000);
  }
  throw Error(`${code} 가 merchant1·merchant2 어느 목록에도 없음`);
}

/** 목록(/m·/ops)에서 번호가 든 줄: role=article 중 이름에 번호가 든 단추(신고 카드)를 가진 것.
 *  P6c 카드 구조가 바뀌어도 '줄 = article, 카드 = 번호가 든 단추'만 지키면 버틴다. 접힌 <details> 안 줄은 보이지 않으므로 잡히지 않는다. */
export const row = (p: Page, code: string) =>
  p.getByRole("article").filter({ has: p.getByRole("button", { name: new RegExp(esc(code)) }) });

const NUM_RE = /-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?/g;
/** 화면 글자 속 숫자(천 단위 쉼표·소수 허용)를 숫자로. last=true 면 마지막 숫자. 숫자가 없으면 NaN */
export function num(s: string, last = false): number {
  const all = s.match(NUM_RE) ?? [];
  const hit = last ? all[all.length - 1] : all[0];
  return hit === undefined ? NaN : Number(hit.replace(/,/g, ""));
}
/** 화면과 같은 한국식 천 단위 쉼표(web/src/lib/number.ts 의 Intl.NumberFormat('ko-KR')) */
export const fmt = (n: number) => new Intl.NumberFormat("ko-KR").format(n);
/** 정규식 안에 넣을 숫자: 쉼표 있는 형식과 없는 형식 둘 다 허용(공개 화면은 쉼표를 안 쓸 수 있다) */
export const numRe = (n: number) => (fmt(n) === String(n) ? String(n) : `(?:${esc(fmt(n))}|${n})`);

/** 대화 상자·서랍이 움직임(200ms 이하)을 마친 뒤 화면 안에 다 들어오는지(오른쪽·아래 잘림 없음, 닫기 단추 보임) */
export async function fitsViewport(p: Page, dlg: import("@playwright/test").Locator, label: string) {
  await sleep(500);
  const vw = p.viewportSize()!;
  const box = (await dlg.boundingBox())!;
  expect.soft(Math.round(box.x), `${label}: 왼쪽 잘림 없음`).toBeGreaterThanOrEqual(0);
  expect.soft(Math.round(box.x + box.width), `${label}: 오른쪽 잘림 없음(뷰포트 ${vw.width})`).toBeLessThanOrEqual(vw.width);
  const close = (await dlg.getByRole("button", { name: /^\s*닫기\s*$/ }).first().boundingBox())!;
  expect.soft(Math.round(close.x + close.width), `${label}: 닫기 단추가 화면 안`).toBeLessThanOrEqual(vw.width);
}
