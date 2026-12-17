import { checkSelect, desktop } from "./check-controls.mjs";
import assert from "node:assert/strict";
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createServer } from "node:http";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { measure } from "./measure-ui.mjs";
import { readOnly } from "./ui-readonly.mjs";

const live = process.argv.includes("--live");
const out = process.env.UI_OUT || `test-results/ui-${live ? "live" : "mock"}`;
const widths = [360, 390, 768, 1024, 1366, 1440];
const rows = [];
let stage = "build",
  app,
  server,
  browser,
  remote,
  page;
mkdirSync(out, { recursive: true });
async function start() {
  process.env.NEXT_PUBLIC_API_MOCKING = live ? "off" : "on";
  if (!live) process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY = "";
  if (!process.argv.includes("--built"))
    execFileSync("npm", ["run", "build"], { stdio: "inherit" });
  const { default: next } = await import("next");
  app = next({ dev: false });
  await app.prepare();
  server = createServer(app.getRequestHandler());
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(live ? 3000 : 0, "127.0.0.1", resolve),
  );
  if (live) {
    stage = "시연 로그인 및 구역 조회";
    remote = await readOnly(process.env.UI_ACCOUNTS);
  }
  browser = await chromium.launch();
}
const button = (name) => page.getByRole("button", { name, exact: true });
const click = (name) => button(name).click();
const wait = (selector) => {
  stage = stage.split(" / ")[0] + " / " + selector;
  return page.locator(selector).first().waitFor();
};
async function open(name, path, ready, role = "public", scenario = "") {
  stage = name;
  if (page) await page.close();
  const local = "http://127.0.0.1:" + server.address().port;
  const baseURL = live ? "http://localhost:3000" : local;
  page = await browser.newPage({
    baseURL,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    reducedMotion: "reduce",
    viewport: { width: 390, height: 844 },
  });
  page.setDefaultTimeout(22000);
  if (live) await page.route(baseURL + "/api/**", remote.route(role));
  await page.goto(
    path +
      (!live && scenario
        ? (path.includes("?") ? "&" : "?") + "mock=" + scenario
        : ""),
  );
  if ((await page.locator(".mock").count()) > 0 === live)
    throw Error("빌드 모드");
  await wait(ready);
}
async function take(name, selector) {
  stage = name;
  if (selector) await wait(selector);
  const modal = await page.locator("dialog[open]").count();
  for (const width of widths) {
    await page.setViewportSize({
      width,
      height: width === 360 ? 640 : width === 1366 ? 768 : width === 1440 ? 789 : 844,
    });
    await page.evaluate(async () => {
      await document.fonts.ready;
      if (!document.querySelector("dialog[open]")) window.scrollTo(0, 0);
      await new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(done)),
      );
    });
    if (name === "time-tools")
      await page
        .locator(".time-tools")
        .evaluate((el) => el.scrollIntoView({ block: "end" }));
    if (await page.locator(".map").count()) await page.waitForTimeout(320);
    const result = await page.evaluate(measure);
    if (!result.elements) throw Error("빈 화면");
    if (!modal && (await page.locator(".basis").count())) {
      const heading = await page.locator(".basis h2").boundingBox();
      for (const tool of await page.locator(".basis-tools button").all()) {
        const box = await tool.boundingBox();
        if (
          box.height !== 32 ||
          box.x < heading.x + heading.width ||
          Math.abs(box.y - heading.y) > 1
        )
          result.issues.push({ type: "basis-tools", heading, box });
      }
    }
    const file = `${name}-${width}.png`;
    await page.screenshot({
      path: join(out, file),
      fullPage: !modal,
      animations: "disabled",
      style: live
        ? ".poster canvas, .poster a { opacity: 0 !important; }"
        : undefined,
      mask: live ? [page.locator(".poster canvas,.poster a")] : [],
      maskColor: "#e3e6eb",
    });
    rows.push({ name, width, file, ...result });
  }
  console.log(
    name,
    rows
      .slice(-widths.length)
      .map((r) => r.issues.length)
      .join("/"),
  );
  writeFileSync(join(out, "results.json"), JSON.stringify(rows, null, 2));
}
async function dropdown(label, name) {
  stage = name;
  await checkSelect(page, label, name, widths, out, rows);
}
async function modal(label, name) {
  await click(label);
  const content = { edit: "fieldset input[name=store]", week: "table" };
  await take(
    name,
    content[name] ? "dialog[open] " + content[name] : "dialog[open]",
  );
  if (name === "edit") {
    await dropdown("유형", "select-category");
    await dropdown("긴급도", "select-urgency");
  }
  if (name === "hide") await dropdown("이유", "select-reason");
  await page.keyboard.press("Escape");
  await page.locator("dialog[open]").waitFor({ state: "detached" });
}
async function staff() {
  await open("ops", "/ops", ".zone", "ops", "enabled");
  await wait(".bars svg");
  stage = "ops / 리포트";
  await button("최근 7일 리포트").waitFor();
  if (live && process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY)
    await wait(".map button.pin");
  await wait(".zone .light");
  await take("ops");
  await desktop(page, "ops", out, rows);
  await dropdown("상권", "select-area");
  const area = page.getByRole("combobox", { name: "상권" });
  const codes = () => page.locator("article .code").allTextContents();
  const prev = await codes();
  const oldZones = await page.locator(".zones").elementHandle();
  await area.click();
  await page.getByRole("option", { name: "건대입구역", exact: true }).click();
  await page
    .getByRole("combobox", { name: "상권" })
    .filter({ hasText: "건대" })
    .waitFor();
  await page.waitForFunction((el) => !el.isConnected, oldZones);
  assert.notDeepEqual(await codes(), prev);
  if (live) {
    await wait(".zone .light");
    if (process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY)
      await wait('.map button.pin[title*="건대"]');
  } else await page.getByText("구역 자료가 없습니다").waitFor();
  await area.click();
  await page.keyboard.press("Home");
  await page.keyboard.press("Space");
  await wait(".zone .light");
  assert.deepEqual(await codes(), prev);
  if (await button("전체 보기").count()) await modal("전체 보기", "hotspots");
  await modal("가게·센서 목록", "places");
  await modal("최근 7일 리포트", "week");
  if (!(await page.locator(".more[open]").count()))
    await page.locator(".more summary").click();
  await take("more");
  await modal("시험 자료 초기화", "reset-dialog");
  if (!(await page.locator(".more[open]").count()))
    await page.locator(".more summary").click();
  await modal("이 기기를 팀 기기로", "device-dialog");
  await page.getByRole("button", { name: /^전체 [\d,]+$/ }).click();
  await page.locator("article .record[data-demo]").first().click();
  await take("drawer", "dialog .timeline");
  await page.locator(".time-tools summary").click();
  await page
    .locator(".time-tools")
    .evaluate((e) => e.scrollIntoView({ block: "end" }));
  await take("time-tools");
  const status = live
    ? await page.locator(".age a").first().getAttribute("href")
    : null;
  await page.keyboard.press("Escape");
  if (live && /^\/s\//.test(status)) {
    await open("status", status, ".steps");
    await take("status");
  }
  await open("gu", "/ops", ".zone", "gu", "gu");
  if (live && process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY)
    await wait(".map button.pin");
  await wait(".zone .light");
  await take("gu", ".bars svg");
  await open("signal", "/ops/signal", ".basis,.empty", "ops");
  await take("signal");
  await desktop(page, "signal", out, rows);
  await dropdown("상권", "select-signal-area");
  await click("15시 예보");
  await take("forecast", ".basis,.empty");
  await click("지금");
  await take("live", ".basis");
  await desktop(page, "live", out, rows);
  await modal("계산식 보기", "formula");
  await click("가정 바꿔 보기");
  await take("assumptions", "input[name=temp]");
  await dropdown("혼잡", "select-congest");
  if (live) await page.keyboard.press("Escape");
  else {
    await click("적용");
    await take("assumed", ".hatch .basis");
  }
  await click("예보 대 실제");
  await take("compare", "main table,main .empty");
  await desktop(page, "compare", out, rows);
  await open("system", "/ops/system", "table", "ops");
  await take("system");
  await desktop(page, "system", out, rows);
  if (await button("파일 기준일 안내").count())
    await modal("파일 기준일 안내", "file-date");
  await open("print", "/ops/print/qr", 'canvas[width="900"]', "ops");
  // A successful BarcodeDetector check has no warning badge.
  await page.waitForFunction(() =>
    [...document.querySelectorAll(".poster canvas")].every(
      (canvas) => canvas.width === 900 && canvas.height === 900,
    ),
  );
  await take("print");
  for (const role of ["merchant1", "duty"]) {
    const name = role === "duty" ? "duty" : "merchant";
    await open(name, "/m", "article .record,.inbox > div .empty", role, name);
    await wait("main summary");
    await take(name);
    await page.locator("main summary").first().click();
    await take(name + "-alerts");
    await page.locator("main summary").first().click();
    if (!live && name === "merchant") {
      await click("노랑 신호일 때 미리 보기");
      await take("preview", "main .card .badge");
    }
    if (name === "duty") {
      for (const [index, tab] of [
        [2, "review"],
        [0, "pending"],
        [3, "done"],
        [1, "open"],
      ]) {
        await page.locator(".tabs button").nth(index).click();
        await wait("article .record,.inbox > div .empty");
        if (index !== 1) await take(tab);
      }
    }
    if (
      name === "merchant" &&
      (await page.locator(".history summary").count())
    ) {
      await page.locator(".history summary").click();
      await take("history");
    }
    await wait("article .record");
    await page.locator("article .record").first().click();
    await take(name + "-detail", ".details .timeline");
    if (name === "merchant") continue;
    for (const [action, label] of [
      ["분류 고치기", "edit"],
      ["신고 숨기기", "hide"],
      ["개인정보 가리기", "mask"],
      ["자치구로 넘기기", "escalate"],
    ])
      await modal(action, label);
    if (!live) {
      await click("열람 확인");
      await click("조치 완료");
      await take("resolve", "dialog[open]");
      await click("정리함");
      await click("초안 만들기");
      await page.waitForFunction(
        () => document.querySelector(".details textarea")?.value,
      );
      await click("회신 승인");
      await take("approve", "dialog[open]");
      await page
        .locator("dialog[open]")
        .getByRole("button", { name: "회신 승인" })
        .click();
      await take("toast", "[data-sonner-toast]");
    }
  }
}
async function resident() {
  const qr = "/r/" + (remote?.qr || "h3Nc8sYd1QeK6uWa");
  for (const [name, path, ready] of [
    ["home", "/", "main h1"],
    ["about", "/about/data", "table"],
    ["login", "/login", "input"],
    ["report", qr, "textarea"],
    ["try", "/try", "textarea"],
  ]) {
    await open(name, path, ready, "public", name === "try" ? "enabled" : "");
    if (name === "home" && new URL(page.url()).pathname === "/about/data")
      await wait("table");
    await take(name);
    if (name === "report") await dropdown("언어", "select-language");
  }
  if (live) return;
  const sample = "가게 앞 음악 소리가 너무 커요.";
  const example = button("예시 문장 넣기");
  if (await example.count()) await example.click();
  else await page.locator("textarea").fill(sample);
  for (const [action, next, name] of [
    ["보내기", "열람 확인", "try-shop"],
    ["열람 확인", "조치 완료", "try-action"],
    ["조치 완료", "초안 만들기", "try-duty"],
    ["초안 만들기", "회신 승인", "try-draft"],
    ["회신 승인", "다시 체험", "try-reply"],
  ]) {
    await click(action);
    await button(next).waitFor();
    await take(name);
  }
  await open("language", qr, ".select");
  for (const [lang, title] of [
    ["en", "What happened?"],
    ["ja", "何がありましたか？"],
    ["zh", "发生了什么事？"],
  ]) {
    await page.locator(".select").click();
    if (lang === "en") {
      await page.keyboard.press("e");
      await page.keyboard.press("Enter");
    } else await page.locator(`[role=option][data-value=${lang}]`).click();
    await page.getByRole("heading", { name: title }).waitFor();
    await take("report-" + lang);
  }
  const status = JSON.parse(
    readFileSync("../contracts/mock/create_report_201.json", "utf8"),
  ).status_path;
  for (const [name, scenario, selector] of [
    ["status", "", ".steps"],
    ["reply", "replied", ".reply"],
    ["handover", "escalated", ".steps"],
    ["not-found", "empty", ".problem"],
  ]) {
    await open(name, status, selector, "public", scenario);
    await take(name);
  }
  for (const [name, scenario] of [
    ["receipt", ""],
    ["emergency", "emergency"],
    ["rate", "ratelimit"],
    ["validation", "too_long"],
    ["send-error", "error_send"],
  ]) {
    await open(name, qr, "textarea", "public", scenario);
    await page.locator("textarea").fill(sample);
    await click("보내기");
    await take(name, ".ticket,.problem");
  }
  for (const [name, path, sc, selector] of [
    ["closed", qr, "closed", "h1"],
    ["invalid", qr, "invalid_qr", ".problem"],
    ["offline", qr, "offline", ".problem"],
    ["error", qr, "error", ".problem"],
    ["denied", "/ops", "merchant", ".problem"],
    ["ops-empty", "/ops", "empty", ".ratios"],
    ["inbox-empty", "/m", "empty", ".inbox > div .empty"],
    ["signal-empty", "/ops/signal", "empty", "main .empty"],
    ["disabled", "/try", "", "h1"],
  ]) {
    await open(name, path, selector, "public", sc);
    await take(name);
    if (name === "signal-empty") {
      await click("15시 예보");
      await take("forecast-empty", "main .empty");
    }
  }
}
try {
  await start();
  await staff();
  await resident();
  const styles = [...new Set(rows.flatMap((r) => r.styles))];
  if (styles.length > 1)
    for (const row of rows)
      if (row.styles.length) row.issues.push({ type: "select-style" });
  const total = rows.reduce((n, r) => n + r.issues.length, 0);
  writeFileSync(join(out, "results.json"), JSON.stringify(rows, null, 2));
  console.log({
    styles,
    screens: rows.length,
    total,
    readErrors: remote?.errors.length,
  });
  if (total || remote?.errors.length) process.exitCode = 1;
} catch (e) {
  console.error(
    "검사 중단:",
    stage,
    e.name,
    remote?.errors,
    live ? "" : e.message.split("\n")[0],
  );
  process.exitCode = 2;
} finally {
  await browser?.close();
  await remote?.close();
  server?.close();
  await app?.close();
}
