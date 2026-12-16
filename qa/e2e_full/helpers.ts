import { test, expect, request as pwRequest, type APIRequestContext, type Browser, type Page } from "@playwright/test";
import { appendFileSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import { SHOTS, STATE, type Role } from "./paths";
// 공통 도우미: 역할별 브라우저 열기(콘솔 오류·실패 요청 수집), 시험 신고 만들기(번호 기록 → teardown 정리), 직원 API.

/** 시험 신고 글 머리표. 운영 화면에서 시험 신고를 눈으로 가려낼 수 있게 한다. */
export const QA_TAG = "[QA시험]";
export const CSRF = { "X-Requested-With": "dalbit-web" };
export const kstStamp = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(11, 19);
export const qrToken = () => readFileSync(join(STATE, "qr.txt"), "utf8").trim();

/** 이 실행에서 만든 신고 번호를 기록한다(global-teardown 이 is_test·보관 처리). */
export function track(code: string) {
  const run = process.env.QA_RUN_ID;
  if (run) appendFileSync(join(STATE, `created-${run}.txt`), code + "\n");
}

export type Watch = { errors: string[]; failed: string[]; allow: (re: RegExp) => void };
const watches: Watch[] = [];
/**
 * 역할(null = 주민·비로그인)로 새 창을 연다. 콘솔 오류·pageerror·CSP 위반·실패한 요청(네트워크 실패, 5xx, 의도하지 않은 4xx)을 모은다.
 * 의도한 4xx 는 w.allow(/경로 정규식/) 로 미리 허용한다.
 */
export async function open(browser: Browser, role: Role | null, tag = role ?? "주민"): Promise<{ page: Page; w: Watch }> {
  const ctx = await browser.newContext({
    ...test.info().project.use,
    storageState: role ? join(STATE, role + ".json") : undefined,
  });
  const page = await ctx.newPage();
  const allowed: RegExp[] = [];
  const w: Watch = { errors: [], failed: [], allow: (re) => allowed.push(re) };
  watches.push(w);
  page.on("console", (m) => {
    if (m.type() === "error") {
      const t = m.text();
      // 의도한 4xx 응답은 브라우저가 'Failed to load resource' 콘솔 오류로도 찍는다 → 허용 목록과 같은 기준으로 거른다
      if (/Failed to load resource: the server responded with a status of 4\d\d/.test(t) && allowed.some((re) => re.test(m.location().url ?? ""))) return;
      w.errors.push(`[${tag}] ${t} @ ${page.url()}`);
    }
  });
  page.on("pageerror", (e) => w.errors.push(`[${tag}] pageerror ${e.message} @ ${page.url()}`));
  page.on("requestfailed", (r) => {
    const f = r.failure()?.errorText ?? "";
    // 화면 이동·폴링 취소로 끊긴 요청(net::ERR_ABORTED)은 실패로 보지 않는다
    if (/ERR_ABORTED|NS_BINDING_ABORTED|cancelled/i.test(f)) return;
    w.failed.push(`[${tag}] ${r.method()} ${r.url()} ${f}`);
  });
  page.on("response", (r) => {
    const s = r.status();
    if (s < 400) return;
    const u = r.url();
    if (s < 500 && allowed.some((re) => re.test(u))) return;
    w.failed.push(`[${tag}] HTTP ${s} ${r.request().method()} ${u}`);
  });
  await page.exposeFunction("__cspViolation", (d: string) => w.errors.push(`[${tag}] CSP ${d} @ ${page.url()}`));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) =>
      (window as unknown as { __cspViolation: (d: string) => void }).__cspViolation(`${e.effectiveDirective} ${e.blockedURI}`),
    );
  });
  return { page, w };
}

/** 각 시험 끝에 부른다: 연 창 전부 콘솔 오류 0·실패 요청 0. (test.afterEach 에서 assertClean() 호출) */
export function assertClean() {
  const errors = watches.flatMap((w) => w.errors);
  const failed = watches.flatMap((w) => w.failed);
  watches.length = 0;
  expect.soft(errors, "콘솔 오류 0").toEqual([]);
  expect.soft(failed, "실패한 네트워크 요청 0(의도한 4xx 제외)").toEqual([]);
}

export async function shot(p: Page, name: string) {
  mkdirSync(SHOTS, { recursive: true });
  const file = join(SHOTS, `${test.info().project.name}-${name}.png`);
  await p.screenshot({ path: file, fullPage: true });
  return file;
}

export async function noHorizontalOverflow(p: Page) {
  const [sw, cw] = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  expect.soft(sw, `가로 넘침 ${p.url()}`).toBeLessThanOrEqual(cw);
}

/** 역할 쿠키를 가진 API 문맥(CSRF 헤더 포함). */
export async function staffApi(role: Role): Promise<APIRequestContext> {
  return pwRequest.newContext({
    baseURL: test.info().project.use.baseURL,
    storageState: join(STATE, role + ".json"),
    extraHTTPHeaders: CSRF,
  });
}

export type Created = { code: string; token: string; statusPath: string; id?: string };
/** 주민 API로 시험 신고를 하나 만든다(글 앞에 QA_TAG). 번호는 자동 기록. */
export async function createReport(text: string, lang = "ko"): Promise<Created> {
  const ctx = await pwRequest.newContext({ baseURL: test.info().project.use.baseURL });
  await ctx.get(`/api/v1/public/zones/${qrToken()}`); // 기기 쿠키 받기(화면과 같은 순서)
  const r = await ctx.post("/api/v1/public/reports", {
    headers: { "Idempotency-Key": randomUUID() },
    data: { qr_token: qrToken(), text: `${QA_TAG} ${text}`, lang },
  });
  expect(r.status(), await r.text()).toBe(201);
  const b = await r.json();
  track(b.public_code);
  await ctx.dispose();
  return { code: b.public_code, token: b.status_token, statusPath: b.status_path };
}

/** 직원 목록에서 번호로 신고 id 를 찾는다(최대 limit 200). */
export async function reportId(api: APIRequestContext, code: string): Promise<string> {
  for (let i = 0; i < 10; i++) {
    const r = await api.get("/api/v1/reports?limit=200");
    const hit = (await r.json()).items.find((x: { public_code: string }) => x.public_code === code);
    if (hit) return hit.id;
    await new Promise((s) => setTimeout(s, 1000));
  }
  throw Error(`목록에서 ${code} 를 못 찾음`);
}
