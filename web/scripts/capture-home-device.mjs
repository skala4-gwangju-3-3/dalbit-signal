import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const baseURL = process.env.BASE || "https://dalbit-signal.vercel.app";
const output = new URL("../public/device/", import.meta.url);
const phone = { width: 390, height: 844 };
const tablet = { width: 1280, height: 800 };
const screens = new Map();
const fixture = (name) => JSON.parse(readFileSync(new URL(`../../contracts/mock/${name}.json`, import.meta.url), "utf8"));
const browser = await chromium.launch();

async function open(viewport, role) {
  const page = await browser.newPage({
    baseURL, viewport, deviceScaleFactor: 2, reducedMotion: "reduce",
    locale: "ko-KR", timezoneId: "Asia/Seoul", serviceWorkers: process.env.MOCK_SW ? "allow" : "block",
  });
  page.setDefaultTimeout(15000);
  // The only POST allowed is the read-only guest cookie exchange.
  await page.route("**/*", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (["GET", "HEAD", "OPTIONS"].includes(request.method()) ||
        (role && request.method() === "POST" && url.origin === new URL(baseURL).origin &&
         url.pathname === "/api/v1/auth/guest")) return route.continue();
    return route.abort();
  });
  if (role && process.env.MOCK_SW && role === "처리반") {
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
  if (name === "home-ops") encode(name, "-resize", "1400", "884");
  else encode(name);
  // Don't compete with the font subsets for first paint on 1x displays.
  if (name === "ops") encode("ops-small", "-resize", "1400", "875");
  if (name === "report") encode("report-small", "-resize", "390", "844");
}

async function residents() {
  // Use the app's QR and receipt routes with the two checked-in contract
  // examples. Never submit a report or request a real resident's receipt.
  const page = await open(phone);
  const zone = fixture("public_zone");
  const replied = fixture("public_report_replied");
  if (process.env.MOCK_SW) await page.route("**/api/v1/public/config", (route) => route.fulfill({ json: fixture("public_config") }));
  await page.route("**/api/v1/public/zones/*", (route) => route.fulfill({ json: zone }));
  await page.route("**/api/v1/public/reports/*", (route) => route.fulfill({ json: replied }));
  await page.goto("/r/h3Nc8sYd1QeK6uWa");
  await clean(page);
  await page.locator("textarea").waitFor();
  await capture(page, "report");
  if (process.env.MOCK_SW) {
    // Mock mode: let the checked-in examples below win over the MSW worker.
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Network.enable");
    await cdp.send("Network.setBypassServiceWorker", { bypass: true });
  }
  await page.goto(`/s/${replied.public_code}`);
  await clean(page);
  await page.locator(".reply").waitFor();
  await capture(page, "reply");
  await page.close();
}

async function operations() {
  const page = await open(tablet, "운영");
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

async function homeOps() {
  // /home-ops.webp: the first-screen role card peek (1400x884, 1x).
  const page = await open({ width: 1400, height: 884 }, "운영");
  const area = page.getByRole("combobox", { name: "상권" });
  if (!(await area.innerText()).includes("성수카페거리")) {
    await area.click();
    await page.getByRole("option", { name: "성수카페거리" }).click();
  }
  await page.locator(".bars svg").first().waitFor();
  await page.locator(".queue .tabs button").filter({ hasText: "전체" }).click();
  await page.locator(".queue .record").filter({ hasText: "성수카페거리" }).first().waitFor();
  await page.waitForFunction(() => {
    const tiles = [...document.querySelectorAll(".map img")];
    return tiles.length && tiles.every((img) => img.complete && img.naturalWidth);
  });
  await capture(page, "home-ops");
  await page.close();
}

async function duty() {
  const page = await open(phone, "처리반");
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
  await page.close();
}

try {
  await residents();
  await operations();
  await duty();
  await homeOps();
  mkdirSync(output, { recursive: true });
  for (const [name, bytes] of screens) {
    const target = name === "home-ops" ? new URL("../public/home-ops.webp", import.meta.url) : new URL(`${name}.webp`, output);
    writeFileSync(target, bytes);
  }
} finally {
  await browser.close();
}
