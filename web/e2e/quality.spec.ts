import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync } from "node:fs";
import { readFileSync } from "node:fs";
import { parse } from "yaml";
const status = JSON.parse(
  readFileSync("../contracts/mock/create_report_201.json", "utf8"),
).status_path;
const reportPath = "/r/h3Nc8sYd1QeK6uWa";
const routes: [string, string, string][] = [
  ["home", "/", "main h1"],
  ["report", reportPath, "textarea"],
  ["status", status, ".steps"],
  ["about", "/about/data", "table"],
  ["login", "/login", "input"],
  ["duty", "/m", "article .record"],
  ["merchant", "/m?mock=merchant", "article .handle button"],
  ["ops", "/ops", ".zone"],
  ["roster", "/ops/duty", ".week-grid"],
  ["signal", "/ops/signal", ".basis"],
  ["system", "/ops/system", "table"],
  ["print", "/ops/print/qr", "canvas"],
  ["gu", "/ops?mock=gu", ".zone"],
];
async function ready(p: Page, path: string, selector: string) {
  await p.goto(path);
  await p.locator(selector).first().waitFor();
  if (path.includes("print"))
    await expect(p.locator("canvas").first()).toHaveAttribute("width", "900");
  if (path === "/ops" || path.startsWith("/ops?"))
    await p.locator(".bars svg").first().waitFor();
  if (path === "/ops") await p.locator(".queue article").first().waitFor();
  await p.evaluate(() => document.fonts.ready);
}
const schemas = parse(readFileSync("../contracts/openapi.yaml", "utf8"))
  .components.schemas;
const codes = [
  "Category",
  "Urgency",
  "ReportStatus",
  "AiSource",
  "Role",
  "ReviewReason",
  "ForecastBasis",
  "NoiseBasis",
  "Freshness",
  "ResolveCode",
  "HideReason",
  "ReportTab",
  "SignalLevel",
].flatMap((key) => schemas[key].enum);
const codePattern = new RegExp("\\b(" + codes.join("|") + ")\\b");
for (const [name, path, selector] of routes)
  test(`E14 E15 E18 E20 ${name}`, async ({ page: p }) => {
    const errors: string[] = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error" || m.text().includes("Content Security Policy"))
        errors.push(m.text().split("?")[0].slice(0, 180));
    });
    await ready(p, path, selector);
    const brand = p.locator(name === "home" ? ".sign" : ".nav .brand");
    await expect(brand).toHaveText("달빛신호등");
    if (name === "home") {
      await expect(p).toHaveURL("/");
      await expect(p.locator("h1")).toHaveText("오늘 밤 야장, 어느 골목을 살필까요?");
      await expect(p.locator(".note")).toHaveText("회원가입·직원 계정 없이 바로 둘러보기");
      await expect(p.locator(".actions")).toContainText("사용법");
      await expect(p.locator(".actions a")).toHaveCount(2);
      await expect(p.locator(".device-steps button")).toHaveText([
        "민원 위험도", "QR 민원 접수", "상생지원단 회신",
      ]);
      await expect(p.locator(".data tbody tr")).toHaveCount(6);
      await expect(p.locator(".data")).toContainText("창동 5곳");
      await expect(p.locator("body")).not.toContainText(/공개 저장소|GitHub|주민 확인|주민 민원/i);
      await expect(p.locator('a[href*="github.com"]')).toHaveCount(0);
      for (const device of ["tablet", "phone"]) {
        await expect(p.locator(`.shots .${device} img`).first()).toHaveAttribute("loading", "eager");
      }
      await expect(p.locator("figcaption")).toHaveText(/오후 3시 예보/);
      for (const href of ["/signal", "#howto", "/guest", "/login", "/about/data"])
        await expect(p.locator(`a[href="${href}"]:visible`).first()).toBeVisible();
    } else {
      await expect(brand.locator(".moon")).toHaveText("달빛");
      await expect(brand.locator(".moon")).toHaveCSS("color", "rgb(241, 232, 200)");
    }
    if (name === "ops" || name === "gu") {
      await expect(p.getByText(/현장 확인 전 임시 경계/)).toHaveCount(1);
      await expect(p.locator(".zone").filter({ hasText: "(임시)" })).toHaveCount(0);
    }
    mkdirSync("test-results/screens", { recursive: true });
    for (const width of [360, 390, 768, 1024, 1280, 1366, 1440]) {
      const height =
        width === 360 ? 640 : width === 1280 ? 720 : width === 1366 ? 768 : width === 1440 ? 789 : 844;
      await p.setViewportSize({ width, height });
      await p.evaluate(() => document.fonts.ready);
      const size = await p.evaluate(() => {
        const el = document.documentElement;
        return {
          x: el.scrollWidth - el.clientWidth,
          y: el.scrollHeight - el.clientHeight,
        };
      });
      expect.soft(size.x, `${name} ${width}`).toBeLessThanOrEqual(0);
      if (name === "home" && width === 1440) {
        const forecast = p.locator(".shots .tablet img").first();
        await expect(forecast).toHaveJSProperty("naturalWidth", 1400);
        await expect(forecast).toBeVisible();
      }
      if (name === "ops") {
        const layout = await p.evaluate(() => {
          const zones = [...document.querySelectorAll(".record.zone")];
          const rows = zones.map((z) => z.getBoundingClientRect());
          return {
            clipped: zones.filter((z) => z.scrollHeight > z.clientHeight)
              .length,
            overlap: rows.some((r, i) => i > 0 && r.top < rows[i - 1].bottom),
            beforeList:
              innerWidth >= 900
                ? rows[0].left > document.querySelector("article")!.getBoundingClientRect().right
                : rows[rows.length - 1].bottom <
                  document.querySelector("article")!.getBoundingClientRect().top,
          };
        });
        expect(layout.clipped).toBe(0);
        expect(layout.overlap).toBe(false);
        if (width < 1200) expect(layout.beforeList).toBe(true);
      }
      if (width >= 1280 && ["ops", "gu"].includes(name))
        expect.soft(size.y).toBeLessThanOrEqual(0);
      if (name === "report" && width === 360)
        expect(
          (await p.locator("button[type=submit]").boundingBox())!.y +
            (await p.locator("button[type=submit]").boundingBox())!.height,
        ).toBeLessThanOrEqual(height);
      if ([390, 1440].includes(width)) {
        await p.screenshot({
          path: `test-results/screens/${name}-${width}.png`,
        });
        const results = await new AxeBuilder({ page: p }).analyze();
        expect
          .soft(
            results.violations
              .filter((v) => ["critical", "serious"].includes(v.impact ?? ""))
              .map((v) => [
                v.id,
                v.nodes.slice(0, 2).map((n) => n.target),
                v.nodes[0].failureSummary,
              ]),
            name + width,
          )
          .toEqual([]);
      }
    }
    const body = await p.locator("body").innerText();
    // The English introduction uses “duty” as a word, not a role code.
    const uiText = name === "home" ? body.replace("merchants' duty team", "") : body;
    expect(uiText).not.toMatch(codePattern);
    expect(body).not.toMatch(/(?<!\/)\bdalbit-[a-z-]+|\b(?:undefined|null|NaN|Invalid Date)\b|\(\s*\)/);
    expect(errors).toEqual([]);
  });
test("긴 글과 가게 이름, 999+건, 빈 자료", async ({ page: p }) => {
  for (const sc of ["long", "many", "empty"]) {
    await ready(p, "/m?mock=" + sc, sc === "empty" ? ".empty" : "article .record");
    if (sc === "many") {
      await expect(p.getByText(/처리할 것 1,001/)).toBeVisible();
      // 실제 API는 limit 상한 200건까지만 준다(mock도 같다).
      expect(await p.locator("article").count()).toBeLessThanOrEqual(200);
    }
    expect(await p.evaluate(() => document.documentElement.scrollWidth)).toBe(
      390,
    );
  }
  await ready(p, reportPath, "textarea");
  await p.locator("textarea").fill("야간 통행".repeat(100));
  await p.getByText("보내기", { exact: true }).click();
  await expect(p.locator(".ticket")).toBeVisible();
});
test("목록이 200건에서 잘리면 화면이 그렇다고 알린다", async ({ page: p }) => {
  await p.setViewportSize({ width: 1440, height: 789 });
  await ready(p, "/ops?mock=capped", "article .record");
  await expect(p.getByText(/전체 322건이라 최근 200건만/)).toBeVisible();
  await expect(p.getByRole("heading", { name: /최근 200건 기준/ })).toBeVisible();
  await ready(p, "/m?mock=capped", "article .record");
  await expect(p.getByText(/처리할 것 322/)).toBeVisible();
  await expect(p.getByText(/전체 322건 중 최근 200건만/)).toBeVisible();
  // 잘리지 않은 목록에는 안내가 없다.
  await ready(p, "/ops?mock=large", "article .record");
  await expect(p.getByText(/건만 불러왔어요/)).toHaveCount(0);
});
test("직원 화면마다 문서 제목이 다르다", async ({ page: p }) => {
  for (const [path, name] of [
    ["/ops", "운영 현황"],
    ["/ops/duty", "근무표"],
    ["/ops/system", "시스템 상태"],
    ["/m", "민원 처리"],
  ]) {
    await p.goto(path);
    await expect(p.locator("main")).toBeVisible();
    await expect(p).toHaveTitle(new RegExp(`${name} · 달빛신호등$`));
  }
});
test("상생지원단 목록 200건에서도 탭 높이 유지", async ({ page: p }) => {
  await ready(p, "/m?mock=large", ".tabs button");
  await expect(p.locator("article")).toHaveCount(200);
  for (const width of [1024, 1440]) {
    await p.setViewportSize({ width, height: 789 });
    const clipped = await p.locator(".tabs").evaluate((tabs) => {
      const box = tabs.getBoundingClientRect();
      return [...tabs.children].some((tab) => {
        const r = tab.getBoundingClientRect();
        return r.top < box.top || r.bottom > box.bottom;
      });
    });
    expect(clipped, `${width}px 상생지원단 탭 잘림`).toBe(false);
  }
});
test("운영 200건 선택 응답 시간", async ({ page: p }) => {
  await p.setViewportSize({ width: 1440, height: 789 });
  await ready(p, "/ops?mock=large", "article .record");
  await expect(p.locator("article")).toHaveCount(200);
  const duration = await p.evaluate(
    () =>
      new Promise<number>((resolve) => {
        const t = performance.now();
        document.querySelector<HTMLButtonElement>("article button")!.click();
        requestAnimationFrame(() =>
          requestAnimationFrame(() => resolve(performance.now() - t)),
        );
      }),
  );
  console.log("200건 클릭→두 프레임(ms)", duration);
  expect(duration).toBeLessThanOrEqual(200);
  await expect(p.getByRole("dialog")).toContainText("처리 기록");
  await p.keyboard.press("Escape");
  await p.evaluate(() => {
    const durations: number[] = [];
    Object.assign(window, { durations });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries())
        if (
          (e as PerformanceEventTiming & { interactionId: number })
            .interactionId
        )
          durations.push(e.duration);
    }).observe({
      type: "event",
      durationThreshold: 16,
    } as PerformanceObserverInit & { durationThreshold: number });
  });
  await p.locator("article button").first().click();
  await expect(p.getByRole("dialog")).toContainText("처리 기록");
  await p.waitForTimeout(300);
  const events = await p.evaluate(
    () => (window as Window & { durations?: number[] }).durations!,
  );
  console.log(
    "200건 Event Timing(ms)",
    events.length ? Math.max(...events) : "16ms 미만",
  );
  expect(Math.max(0, ...events)).toBeLessThanOrEqual(200);
});

test("R2R-03 /m 탭을 바꾸는 동안에는 '최근 N건만' 안내가 뜨지 않는다", async ({ page: p }) => {
  await p.goto("/m?mock=slow");
  const tabs = p.locator(".tabs button");
  await expect(tabs.first()).toBeVisible();
  const count = async (i: number) => Number(((await tabs.nth(i).innerText()).match(/(\d[\d,]*)\s*$/) ?? [])[1]?.replace(/,/g, "") ?? NaN);
  const counts = [] as number[];
  for (let i = 0; i < (await tabs.count()); i++) counts.push(await count(i));
  const small = counts.indexOf(Math.min(...counts));
  const big = counts.indexOf(Math.max(...counts));
  expect(counts[big]).toBeGreaterThan(counts[small]);
  const busy = p.locator("[aria-busy]").first();
  if ((await tabs.nth(small).getAttribute("aria-pressed")) !== "true") {
    await tabs.nth(small).click();
    await expect(tabs.nth(small)).toHaveAttribute("aria-pressed", "true");
    await expect(busy).toHaveAttribute("aria-busy", "false", { timeout: 10000 });
  }
  await tabs.nth(big).click();
  await expect(busy).toHaveAttribute("aria-busy", "true");
  // 응답(3초)이 오기 전, 이전 탭의 목록이 남아 있는 동안이다.
  await p.waitForTimeout(500);
  await expect(busy).toHaveAttribute("aria-busy", "true");
  // toHaveCount(0)은 안내가 사라질 때까지 기다려 통과하므로, 지금 이 순간의 개수를 바로 센다.
  expect(await p.locator("small", { hasText: /건만 보여 드려요/ }).count()).toBe(0);
  await expect(busy).toHaveAttribute("aria-busy", "false", { timeout: 10000 });
  await expect(p.locator("small", { hasText: /건만 보여 드려요/ })).toHaveCount(0);
});
