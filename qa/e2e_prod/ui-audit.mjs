// P4 프론트 품질 점검(운영 주소): break-ui·fix-layout-shift·mobile-native·review-animations 기준의 측정만 한다.
// 사용: (qa/e2e_prod 에서) node ui-audit.mjs > 결과.json
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
const BASE = process.env.BASE_URL ?? "https://dalbit-signal.vercel.app";
const STATE = process.env.DALBIT_E2E_STATE ?? join(fileURLToPath(new URL("../../.qa-state/e2e_prod/state", import.meta.url)));
const qr = readFileSync(join(STATE, "qr.txt"), "utf8").trim();
const out = {};
const browser = await chromium.launch();
async function ctx(vp, role, mobile = vp.width < 500) {
  return browser.newContext({
    viewport: vp,
    isMobile: mobile,
    hasTouch: mobile,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    storageState: role ? join(STATE, role + ".json") : undefined,
  });
}
const CLS = `(() => { window.__cls = 0; window.__shifts = []; new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.__cls += e.value; window.__shifts.push({ v: +e.value.toFixed(4), src: (e.sources||[]).map(s => s.node ? (s.node.className || s.node.nodeName) + '' : '?').slice(0,3) }); } }).observe({ type: 'layout-shift', buffered: true }); })()`;
async function cls(page, url, wait = 6000) {
  await page.addInitScript(CLS);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: 150, downloadThroughput: (1.6 * 1024 * 1024) / 8, uploadThroughput: (750 * 1024) / 8 });
  await cdp.send("Network.setCacheDisabled", { cacheDisabled: true });
  await page.goto(BASE + url, { waitUntil: "load" });
  await page.waitForTimeout(wait);
  const lcp = await page.evaluate(() => new Promise((r) => new PerformanceObserver((l) => { const e = l.getEntries(); r(Math.round(e[e.length - 1].startTime)); }).observe({ type: "largest-contentful-paint", buffered: true })));
  return { cls: +(await page.evaluate(() => window.__cls)).toFixed(4), lcp_ms: lcp, shifts: await page.evaluate(() => window.__shifts.slice(0, 5)) };
}
// 1) 레이아웃 이동(느린 4G 모의, 캐시 끔) — 실제 운영 주소
out.cls = {};
for (const [name, url, role, vp] of [
  ["r 390", "/r/" + qr, null, { width: 390, height: 844 }],
  ["ops 390", "/ops", "ops", { width: 390, height: 844 }],
  ["ops 1440", "/ops", "ops", { width: 1440, height: 789 }],
  ["m duty 390", "/m", "duty", { width: 390, height: 844 }],
  ["signal 1440", "/ops/signal", "ops", { width: 1440, height: 789 }],
  ["about 390", "/about/data", null, { width: 390, height: 844 }],
]) {
  const c = await ctx(vp, role);
  const p = await c.newPage();
  out.cls[name] = await cls(p, url);
  await c.close();
}
// 2) 모바일 기본: 입력 글자 16px 이상(iOS 확대 방지), 누를 곳 44px, viewport·theme-color
{
  const c = await ctx({ width: 390, height: 844 }, null);
  const p = await c.newPage();
  await p.goto(BASE + "/r/" + qr);
  await p.getByRole("textbox").waitFor();
  out.mobile = await p.evaluate(() => {
    const small = [...document.querySelectorAll("button, a, select, input, textarea, summary, [role=button]")]
      .filter((e) => e.offsetParent)
      .map((e) => { const r = e.getBoundingClientRect(); return { t: (e.innerText || e.getAttribute("aria-label") || e.tagName).slice(0, 20), w: Math.round(r.width), h: Math.round(r.height) }; })
      .filter((x) => x.h < 44 || x.w < 44);
    const fonts = [...document.querySelectorAll("input, textarea, select")].map((e) => parseFloat(getComputedStyle(e).fontSize));
    return {
      viewport: document.querySelector("meta[name=viewport]")?.content,
      theme: document.querySelector("meta[name=theme-color]")?.content ?? null,
      input_font_min: Math.min(...fonts),
      small_targets: small,
      body_overscroll: getComputedStyle(document.documentElement).overscrollBehaviorY,
      tap_highlight: getComputedStyle(document.body).webkitTapHighlightColor,
    };
  });
  // break-ui: 500자·501자·이모지·한 단어 긴 글
  const ta = p.getByRole("textbox");
  await ta.fill("가".repeat(500));
  out.break_500 = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, counter: document.body.innerText.match(/\d+\s*\/\s*500/)?.[0] ?? null }));
  await ta.fill("😀👨‍👩‍👧‍👦" + "x".repeat(300));
  out.break_longword = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  await ta.fill("가".repeat(501));
  out.break_501_value_len = (await ta.inputValue()).length;
  await c.close();
}
// 3) 운영 화면: 1280×720·1440×789 세로 넘침 + 패널 안에서 잘린 내용(overflow hidden인데 넘침)
out.ops_fit = {};
for (const vp of [{ width: 1280, height: 720 }, { width: 1440, height: 789 }]) {
  const c = await ctx(vp, "ops", false);
  const p = await c.newPage();
  await p.goto(BASE + "/ops");
  await p.locator("article").first().waitFor();
  await p.waitForTimeout(3000);
  out.ops_fit[vp.width + "x" + vp.height] = await p.evaluate(() => {
    const clipped = [...document.querySelectorAll("main *")]
      .filter((e) => { const s = getComputedStyle(e); return /hidden|clip/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 2 && e.clientHeight > 0; })
      .map((e) => ({ el: e.tagName + "." + String(e.className).slice(0, 40), sh: e.scrollHeight, ch: e.clientHeight }));
    const scrollers = [...document.querySelectorAll("main *")]
      .filter((e) => { const s = getComputedStyle(e); return /auto|scroll/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 2; })
      .map((e) => ({ el: e.tagName + "." + String(e.className).slice(0, 40), sh: e.scrollHeight, ch: e.clientHeight }));
    // 지도 위 이름표 겹침
    const labels = [...document.querySelectorAll(".map .pin")].filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect());
    let overlaps = 0;
    for (let i = 0; i < labels.length; i++) for (let j = i + 1; j < labels.length; j++) { const a = labels[i], b = labels[j]; if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) overlaps++; }
    const pinTexts = [...document.querySelectorAll(".map .pin")].map((e) => e.innerText.trim()).slice(0, 12);
    return { doc: [document.documentElement.scrollHeight, innerHeight], clipped, scrollers, pins: labels.length, pin_overlaps: overlaps, pinTexts };
  });
  await p.screenshot({ path: join(STATE, `ops-${vp.width}.png`) });
  await c.close();
}
// 4) 움직임: 배포 CSS의 transition/animation 시간, reduced-motion 규칙
{
  const c = await ctx({ width: 1440, height: 789 }, "ops", false);
  const p = await c.newPage();
  await p.goto(BASE + "/ops");
  await p.locator("article").first().waitFor();
  out.motion = await p.evaluate(() => {
    const durs = new Set(); let reduced = 0; let transitionAll = 0;
    for (const sh of document.styleSheets) {
      let rules; try { rules = sh.cssRules; } catch { continue; }
      const walk = (rs) => { for (const r of rs) {
        if (r.media && /prefers-reduced-motion/.test(r.media.mediaText)) reduced++;
        if (r.cssRules) walk(r.cssRules);
        if (r.style) {
          for (const k of ["transition-duration", "animation-duration"]) { const v = r.style.getPropertyValue(k); if (v) durs.add(k[0] + ":" + v); }
          const t = r.style.getPropertyValue("transition-property"); if (/\ball\b/.test(t)) transitionAll++;
        }
      } };
      walk(rules);
    }
    return { durations: [...durs], reduced_motion_blocks: reduced, transition_all: transitionAll };
  });
  // 서랍 열기 동작 시간(첫 기록 클릭)
  await c.close();
}
await browser.close();
console.log(JSON.stringify(out, null, 1));
