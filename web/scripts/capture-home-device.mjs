import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const baseURL = process.env.BASE || "https://dalbit-signal.vercel.app";
// A local mock build can use the read-only guest map from a deployed build.
const mapURL = process.env.MAP_BASE || baseURL;
if (process.env.MOCK_SW && !["localhost", "127.0.0.1"].includes(new URL(baseURL).hostname)) {
  throw new Error("MOCK_SW requires a local BASE");
}
const output = new URL("../public/device/", import.meta.url);
const phone = { width: 390, height: 844 };
const tablet = { width: 1280, height: 800 };
const screens = new Map();
const fixture = (name) => JSON.parse(readFileSync(new URL(`../../contracts/mock/${name}.json`, import.meta.url), "utf8"));
const browser = await chromium.launch();

async function open(viewport, role, origin = baseURL) {
  const page = await browser.newPage({
    baseURL: origin, viewport, deviceScaleFactor: 2, reducedMotion: "reduce",
    locale: "ko-KR", timezoneId: "Asia/Seoul", serviceWorkers: process.env.MOCK_SW && origin === baseURL ? "allow" : "block",
  });
  page.setDefaultTimeout(15000);
  // The only POST allowed is the read-only guest cookie exchange.
  await page.route("**/*", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (["GET", "HEAD", "OPTIONS"].includes(request.method()) ||
        (role && request.method() === "POST" && url.origin === new URL(origin).origin &&
         url.pathname === "/api/v1/auth/guest")) return route.continue();
    return route.abort();
  });
  if (role && process.env.MOCK_SW && role === "상생지원단") {
    // Mock mode only has an ops guest; the mock API picks the duty fixture from this key.
    await page.addInitScript(() => localStorage.setItem("dalbit.mock.role", JSON.stringify("duty")));
    await page.goto("/m");
    await page.locator("main").first().waitFor();
    await clean(page);
  } else if (role) {
    await page.goto("/guest");
    await page.getByRole("button", { name: new RegExp(`^${role}`) }).click();
    await page.locator(".guest-bar").filter({ hasText: role }).first().waitFor();
    await clean(page);
  }
  return page;
}

async function clean(page) {
  await page.addStyleTag({ content: `
    .guest-bar, .mock, [data-sonner-toaster], .guide-fab, .guide-box, nextjs-portal { display: none !important; }
  ` });
}

async function capture(page, name) {
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.fonts.ready);
  const png = await page.screenshot({ animations: "disabled", scale: "device" });
  function encode(file, ...options) {
    const image = execFileSync("cwebp", ["-quiet", "-q", "82", ...options, "-o", "-", "--", "-"], { input: png });
    screens.set(file, image);
    console.log(`${file}.webp: ${image.length} bytes`);
  }
  encode(name);
  // Don't compete with the font subsets for first paint on 1x displays.
  if (name === "forecast") encode("forecast-small", "-resize", "1400", "875");
  if (name === "signal") encode("signal-small", "-resize", "390", "844");
}

async function signals() {
  const page = await open(phone);
  await page.goto(process.env.MOCK_SW ? "/signal?mock=yajang" : "/signal");
  await clean(page);
  await page.locator("tbody[data-area] td[aria-label]").first().waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll("tbody[data-area]")]
    .every((row) => row.querySelector("td[aria-label]") || row.dataset.mode === "pattern"));
  await capture(page, "signal");
  await page.close();

  const board = await open(tablet, process.env.MOCK_SW ? undefined : "운영");
  await board.goto("/ops/signal?run=daily_15");
  await clean(board);
  await board.locator(".basis").first().waitFor();
  await board.getByText(/오후 3시에 고정한 예보/).first().waitFor();
  await capture(board, "forecast");
  await board.close();
}

async function report() {
  // The contract example opens the QR form without submitting a report.
  const page = await open(phone);
  const zone = fixture("public_zone");
  if (process.env.MOCK_SW) await page.route("**/api/v1/public/config", (route) => route.fulfill({ json: fixture("public_config") }));
  await page.route("**/api/v1/public/zones/*", (route) => route.fulfill({ json: zone }));
  await page.goto("/r/h3Nc8sYd1QeK6uWa");
  await clean(page);
  const message = page.locator("textarea");
  await message.fill("가게 앞에서 30분째 큰 소리로 떠들고 있어요.");
  await message.blur();
  await capture(page, "report");
  await page.close();
}

async function operations() {
  const page = await open(tablet, "운영", mapURL);
  const area = page.getByRole("combobox", { name: "상권" });
  if (!(await area.innerText()).includes("성수카페거리")) {
    await area.click();
    await page.getByRole("option", { name: "성수카페거리" }).click();
  }
  await page.locator(".bars svg").first().waitFor();
  await page.locator(".queue .tabs button").filter({ hasText: "전체" }).click();
  const cards = page.locator(".queue .record").filter({ hasText: "성수카페거리" });
  await cards.first().waitFor();
  await page.waitForFunction(() => {
    const tiles = [...document.querySelectorAll(".map img")];
    return tiles.length && tiles.every((img) => img.complete && img.naturalWidth);
  });
  await page.evaluate(() => document.fonts.ready);
  await cards.first().evaluate((el) => el.scrollIntoView({ block: "start", behavior: "instant" }));
  await capture(page, "ops");
  await page.close();
}

async function duty() {
  const page = await open(phone, "상생지원단");
  const example = fixture("report_detail");
  const reports = page.locator("article .record")
    .filter({ hasText: example.zone_name })
    .filter({ hasText: example.summary_ko });
  for (const tab of process.env.MOCK_SW ? [] : ["회신 대기", "처리할 것"]) {
    const button = page.locator(".tabs button").filter({ hasText: tab });
    await button.click();
    await page.locator('.inbox > [aria-busy="false"]').waitFor();
    if (await reports.count()) break;
  }
  if (!process.env.MOCK_SW && await reports.count()) {
    await reports.first().click();
  } else {
    // After a demo reset the sample may no longer be in the open queue.
    await page.route(`**/api/v1/reports/${example.id}`, (route) => route.fulfill({ json: example }));
    await page.goto(`/m?report=${example.id}`);
    await clean(page);
  }
  const approval = page.getByRole("button", { name: /회신 승인/ });
  await approval.waitFor();
  // Only the local MSW browser changes state. Never send or approve a reply.
  if (process.env.MOCK_SW) {
    await page.locator(".mock").waitFor({ state: "attached" });
    for (const name of ["열람 확인", "조치 완료", "주의를 줌"]) {
      await page.getByRole("button", { name, exact: true }).click();
    }
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    const reply = page.getByLabel("회신 글");
    await reply.fill(fixture("reply_draft_template").text);
    await reply.blur();
    await page.locator("button:enabled").filter({ hasText: "회신 승인" }).waitFor();
  }
  await page.evaluate(() => document.fonts.ready);
  await page.locator(".deadline").first().evaluate((el) => {
    window.scrollTo({ top: window.scrollY + el.getBoundingClientRect().top - 10, behavior: "instant" });
  });
  await page.waitForFunction(() => {
    const button = [...document.querySelectorAll("button")].find((el) => /회신 승인/.test(el.getAttribute("aria-label") || el.textContent));
    const rect = button.getBoundingClientRect();
    return rect.top > 0 && rect.bottom < innerHeight;
  });
  await capture(page, "duty");
  await page.setViewportSize(tablet);
  if (process.env.MOCK_SW) {
    await page.locator(".tabs button").filter({ hasText: "회신 대기" }).click();
    await reports.first().click();
    await approval.waitFor();
  }
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await page.locator(".inbox .tabs").waitFor();
  await capture(page, "detail");
  await page.close();
}

try {
  await signals();
  await report();
  await duty();
  await operations();
  mkdirSync(output, { recursive: true });
  for (const [name, bytes] of screens) {
    writeFileSync(new URL(`${name}.webp`, output), bytes);
  }
} finally {
  await browser.close();
}
