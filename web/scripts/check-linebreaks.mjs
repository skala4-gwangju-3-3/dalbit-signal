import { chromium, request, webkit } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createServer } from "node:http";
import { mkdirSync, writeFileSync, readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import { measureLines } from "./measure-lines.mjs";

const mobile = process.argv.includes("--webkit");
const deployed = process.argv.includes("--deployed");
const live = deployed || process.argv.includes("--live");
const production = "https://dalbit-signal.vercel.app";
const port = live ? 3000 : Number(process.env.LINEBREAK_PORT || 3000);
const origin = deployed ? production : `http://localhost:${port}`;
const output = process.env.LINEBREAK_OUT || "test-results/lines";
mkdirSync(output, { recursive: true });
const widths = [360, 390, 768, 1024, 1366, 1440];
const results = [];
const sessions = new Map();
const cache = new Map();
let queue = Promise.resolve();
let server,
  app,
  browser,
  stage = "준비";
const serial = (fn) => {
  const response = queue.then(fn);
  queue = response.then(
    () => pause(1050),
    () => pause(1050),
  );
  return response;
};
async function session(role) {
  if (sessions.has(role)) return sessions.get(role);
  const api = await request.newContext({
    baseURL: production,
    extraHTTPHeaders: { "X-Requested-With": "dalbit-web" },
  });
  sessions.set(role, api);
  if (role) {
    const demo = parseEnv(readFileSync(process.env.LINEBREAK_ACCOUNTS, "utf8"));
    const email = demo["DEMO_EMAIL_" + role],
      password = demo["DEMO_PASSWORD_" + role];
    if (!email || !password) throw Error("계정 설정");
    const response = await serial(() =>
      api.post("/api/v1/auth/login", {
        maxRedirects: 0,
        headers: { "X-Requested-With": "dalbit-web" },
        data: { email, password },
      }),
    );
    if (response.status() !== 200) throw Error("로그인 " + response.status());
  }
  return api;
}
// Only GETs on the fixed production origin, with in-memory per-role replay.
// Never forward browser cookies, post bodies, redirects, or write auth state to disk.
async function get(role, path) {
  const url = new URL(path, production);
  if (url.origin !== production || !url.pathname.startsWith("/api/"))
    throw Error("조회 주소");
  const key = JSON.stringify([role, path]);
  const api = await session(role);
  if (!cache.has(key))
    cache.set(
      key,
      serial(async () => {
        const response = await api.get(url.href, { maxRedirects: 0 });
        if (!response.ok()) throw Error("조회 " + response.status());
        return response.body();
      }),
    );
  return cache.get(key);
}
async function start() {
  if (deployed || process.argv.includes("--reuse")) return;
  process.env.NEXT_PUBLIC_API_MOCKING = live ? "off" : "on";
  if (!live) process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY = "";
  execFileSync("npm", ["run", "build"], { stdio: "inherit" });
  const next = (await import("next")).default;
  app = next({ dev: false, hostname: "localhost", port });
  await app.prepare();
  server = createServer(app.getRequestHandler());
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(port, "127.0.0.1", resolve),
  );
}
let page,
  ctx,
  failed = false;
async function open(role, path, ready) {
  stage =
    "화면 " +
    path.split(/[?]/)[0].replace(/^\/(r|s)\/.*/, "/$1/") +
    " " +
    (role || "");
  await ctx?.close();
  const storageState =
    deployed && role ? await (await session(role)).storageState() : undefined;
  ctx = await browser.newContext({
    baseURL: origin,
    storageState,
    isMobile: mobile,
    hasTouch: mobile,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    reducedMotion: "reduce",
    serviceWorkers: live ? "block" : "allow",
  });
  if (live) {
    await session(role);
    const current = ctx;
    await ctx.route("**/*", async (route) => {
      const req = route.request(),
        url = new URL(req.url());
      if (req.method() !== "GET") {
        if (url.origin === origin && url.pathname.startsWith("/api/")) {
          failed = true;
          console.error("쓰기 차단", req.method());
        }
        return route.abort();
      }
      if (!url.pathname.startsWith("/api/")) return route.continue();
      if (url.origin !== origin) {
        if (/\.(kakao\.com|daumcdn\.net|kakaocdn\.net)$/.test(url.hostname))
          return route.continue();
        failed = true;
        console.error("다른 출처 요청 차단", stage);
        return route.abort();
      }
      // The initial response is measured, not a later delta from a second snapshot.
      url.searchParams.delete("since");
      try {
        const body = await get(role, url.pathname + url.search);
        await route.fulfill({ body, contentType: "application/json" });
      } catch (e) {
        if (!current.pages().length) return;
        failed = true;
        console.error(
          "조회 실패",
          role,
          /^조회 \d+$/.test(e.message) ? e.message : e.name,
        );
        await route.abort().catch(() => {});
      }
    });
  }
  page = await ctx.newPage();
  if (mobile && !deployed) {
    // WebKit upgrades even loopback HTTP assets to TLS. Keep every other CSP rule.
    await page.route(origin + "/**", async (route) => {
      if (route.request().resourceType() !== "document")
        return route.fallback();
      const response = await route.fetch({ maxRedirects: 0 });
      const headers = response.headers();
      headers["content-security-policy"] = headers[
        "content-security-policy"
      ].replace("; upgrade-insecure-requests", "");
      await route.fulfill({ response, headers });
    });
  }
  page.setDefaultTimeout(18000);
  await page.goto(path, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    () => getComputedStyle(document.body).wordBreak === "keep-all",
  );
  if (!live) await page.locator(".mock").waitFor();
  else if (await page.locator(".mock").count()) throw Error("목 빌드");
  await page.locator(ready).first().waitFor();
  if (path === "/ops/system")
    await page
      .locator(".stats .health").filter({ hasText: /^(정상|일부 저하)$/ })
      .first()
      .waitFor();
  if (ready === ".zone") {
    await page.locator(".zone .light").first().waitFor();
    await page.locator(".health").filter({ hasNotText: "확인 중" }).waitFor();
    if (live && (deployed || process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY))
      await page.locator(".map button.pin").first().waitFor();
  }
}
const button = (name, scope = page) =>
  scope.getByRole("button", { name, exact: true });
const click = async (name, scope) => {
  stage = "단추 " + name;
  await button(name, scope).click();
};
const close = async () => {
  await page.keyboard.press("Escape");
  await page.locator("dialog[open]").last().waitFor({ state: "hidden" });
};
async function scan(name, ready) {
  stage = name;
  if (ready) await page.locator(ready).first().waitFor();
  const counts = [];
  for (const width of widths) {
    stage = name + " " + width;
    await page.setViewportSize({
      width,
      height: width === 360 ? 640 : width === 1366 ? 768 : width === 1440 ? 789 : 844,
    });
    await page.evaluate(async () => {
      window.scrollTo(0, 0);
      await document.fonts.ready;
      for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame);
    });
    if (await page.locator(".map button.pin").count()) await pause(320);
    if (ready && !(await page.locator(ready).first().isVisible()))
      throw Error("표시");
    const row = await page.evaluate(measureLines);
    if (!row.groups) throw Error("빈 검사");
    if (live) for (const issue of row.issues) delete issue.text;
    results.push({ name, width, ...row });
    counts.push(row.issues.length);
    if (!process.argv.includes("--no-shots"))
      await page.screenshot({
        path: join(output, `${width}_${name}.png`),
        fullPage: ![
          "toast",
          "drawer",
          "week",
          "approve",
          "resolve",
          "edit",
          "mask",
          "hide",
          "escalate",
          "device",
          "reset",
        ].includes(name),
        // A late canvas resize can move the next QR after mask geometry is read.
        style: live ? ".poster canvas, .poster a { opacity: 0 !important; }" : undefined,
        mask: live ? [page.locator(".poster canvas,.poster a")] : [],
        maskColor: "#e3e6eb",
      });
  }
  console.log(name, counts.join(" "));
  writeFileSync(join(output, "results.json"), JSON.stringify(results, null, 2));
}
async function check() {
  console.log("폭", widths.join(" "));
  const ops = live ? "ops" : null;
  const zone = live
    ? JSON.parse(await get(ops, "/api/v1/areas"))
        .areas.flatMap((a) => a.zones)
        .find((z) => z.id === "SS-2").qr_token
    : "h3Nc8sYd1QeK6uWa";
  const report = "/r/" + zone;
  await open(null, "/", "main h1");
  if (page.url().includes("/about/data")) await page.locator("table").waitFor();
  await scan("home");
  for (const [name, path, ready] of [
    ["login", "/login", "input"],
    ["about", "/about/data", "table"],
    ["resident", report, "textarea"],
    ["try", live ? "/try" : "/try?mock=enabled", "textarea"],
  ]) {
    await open(null, path, ready);
    await scan(name);
  }
  if (!live) {
    if (await button("예시 문장 넣기").count()) await click("예시 문장 넣기");
    else await page.locator("textarea").fill("가게 앞 음악 소리가 너무 커요.");
    for (const [action, next, name] of [
      ["보내기", "열람 확인", "try-shop"],
      ["열람 확인", "조치 완료", "try-action"],
      ["조치 완료", "초안 만들기", "try-duty"],
      ["초안 만들기", "회신 승인", "try-draft"],
      ["회신 승인", "다시 체험", "try-reply"],
    ]) {
      await click(action);
      await button(next).waitFor();
      await scan(name);
    }
    for (const sc of [
      "invalid_qr",
      "closed",
      "offline",
      "error",
      "ratelimit",
      "too_long",
      "emergency",
      "default",
    ]) {
      const post = ["ratelimit", "too_long", "emergency", "default"].includes(
        sc,
      );
      await open(
        null,
        report + "?mock=" + sc,
        post ? "textarea" : sc === "closed" ? "h1" : "main [role=alert]",
      );
      if (post) {
        await page.locator("textarea").fill("가게 앞 음악 소리가 너무 커요.");
        await click("보내기");
      }
      await scan(
        sc === "default" ? "receipt" : sc,
        post
          ? ["default", "emergency"].includes(sc)
            ? ".ticket"
            : "main [role=alert]"
          : null,
      );
    }
    const status = await page.locator(".ticket a.btn").getAttribute("href");
    for (const sc of ["default", "replied", "escalated", "empty"]) {
      await open(
        null,
        status + "&mock=" + sc,
        sc === "empty" ? ".problem" : ".steps",
      );
      await scan("status-" + sc);
    }
    for (const [name, path, ready] of [
      ["not-found", "/missing-page", "main h1"],
      ["ops-empty", "/ops?mock=empty", ".ratios"],
      ["duty-empty", "/m?mock=empty", ".empty"],
      ["denied", "/ops?mock=merchant", ".problem"],
      ["busy", "/m?mock=many", "article"],
      ["disabled", "/try", "h1"],
    ]) {
      await open(null, path, ready);
      await scan(name);
    }
  }
  await open(ops, "/ops/duty", ".week-grid");
  await scan("roster");
  await click("근무 추가");
  await scan("roster-editor", "dialog .shift-form");
  await close();
  await open(ops, "/ops/system", "table");
  await scan("system");
  await open(ops, "/ops/print/qr", 'canvas[width="900"]');
  await scan("qr");
  await open(ops, "/ops/signal", deployed ? ".basis,.empty" : ".basis");
  await scan("signal");
  for (const [tab, name] of [
    ["15시 예보", "forecast"],
    ["지금", "now"],
  ]) {
    await click(tab);
    await scan(name, ".basis,.empty");
  }
  if (await button("예보 대 실제").count()) {
    await click("예보 대 실제");
    await scan("compare", ".card");
  }
  if (!live) {
    await open(null, "/ops/signal?mock=empty", ".empty");
    await click("15시 예보");
    await scan("forecast-empty", ".empty");
    await open(null, "/ops/signal?mock=stale", ".basis");
    await click("가정 바꿔 보기");
    await click("적용");
    await page.locator(".hatch .basis").waitFor();
    await scan("assumed");
    await click("계산식 보기");
    await scan("formula", "dialog");
    await close();
  }
  await open(live ? "gu" : null, live ? "/ops" : "/ops?mock=gu", ".zone");
  await scan("gu", ".ratios");
  await open(ops, live ? "/ops" : "/ops?mock=enabled", ".zone");
  await page.locator(".bars svg").first().waitFor();
  await button("최근 7일 리포트").waitFor();
  await scan("ops");
  await page.locator(".notifications summary").click();
  await scan("ops-alerts", ".notice-panel");
  await page.keyboard.press("Escape");

  await click("최근 7일 리포트");
  await scan("week", "dialog table");
  await close();
  await page.getByRole("button", { name: /^전체 [\d,]+$/ }).click();
  await page.locator("article .record[data-demo]").first().click();
  await scan("drawer", "dialog .timeline");
  await page.locator(".time-tools summary").click();
  const status = live ? await page.locator(".age a").first().getAttribute("href") : null;
  await close();
  for (const [name, text] of [
    ["reset", "시험 자료 초기화"],
    ["device", "이 기기를 팀 기기로"],
  ]) {
    if(!await page.locator(".more[open]").count()) await page.locator(".more summary").click();
    await click(text);
    await scan(name, "dialog");
    await close();
  }
  if (live) {
    if (!status.startsWith("/s/")) throw Error("시연 신고 주소");
    await open(null, status, ".steps");
    await scan("status-default");
  }
  for (const shop of [true, false]) {
    const role = shop ? "merchant" : "duty";
    await open(
      live ? (shop ? "merchant1" : "duty") : null,
      live ? "/m" : "/m?mock=" + role,
      "article .record",
    );
    await page.locator("summary").first().waitFor();
    await scan(role);
    await page.locator("summary").first().click();
    await scan(role + "-alerts");
    await page.locator("summary").first().click();
    if (!live && shop) {
      await click("노랑 신호일 때 미리 보기");
      await page.getByText("가정값").waitFor();
      await scan("actions");
    }
    const record = live
      ? page.locator("article .record").first()
      : page.locator("article .record").filter({ hasText: "SS2-K7QM" });
    await record.click();
    await scan(role + "-detail", ".details .timeline");
  }
  for (const [name, text] of [
    ["edit", "분류 고치기"],
    ["mask", "개인정보 가리기"],
    ["hide", "신고 숨기기"],
    ["escalate", "자치구로 넘기기"],
  ]) {
    await click(text);
    await scan(
      name,
      name === "edit" ? "dialog fieldset input[name=store]" : "dialog",
    );
    await close();
  }
  if (live) return;
  await click("열람 확인");
  await click("조치 완료");
  await scan("resolve", "dialog");
  await click("정리함");
  await click("초안 만들기");
  await button("회신 승인").click();
  await scan("approve", "dialog");
  await click("회신 승인", page.getByRole("dialog"));
  await scan("toast", "[data-sonner-toast]");
}
try {
  await start();
  browser = await (mobile ? webkit : chromium).launch();
  await check();
  if (failed) {
    stage = "운영 조회 실패";
    throw Error("조회 실패");
  }
  const n = results.reduce((n, row) => n + row.issues.length, 0);
  console.log(
    `${results.length}개 화면·폭, ${n}건`,
    join(output, "results.json"),
  );
  if (n) process.exitCode = 1;
} catch (e) {
  console.error("검사 중단:", stage, live ? e.name : e.message);
  process.exitCode = 2;
} finally {
  await browser?.close();
  for (const api of sessions.values()) await api.dispose();
  server?.close();
  await app?.close();
}
