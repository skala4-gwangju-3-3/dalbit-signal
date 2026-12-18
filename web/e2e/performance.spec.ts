import { test, expect } from "@playwright/test";
import { setupServer } from "msw/node";
import { handlers } from "../src/mocks/handlers";
import { readFileSync } from "node:fs";
// A second run measures the shipping JS without paying the browser MSW bootstrap cost.
const shipping = process.env.NEXT_PUBLIC_API_MOCKING === "off";
const server = setupServer(...handlers);
test.beforeAll(() => {
  if (shipping) server.listen({ onUnhandledFrame: "bypass" });
});
test.afterAll(() => {
  if (shipping) server.close();
});
test.beforeEach(async ({ page }) => {
  if (shipping)
    await page.route("http://localhost:3123/api/**", async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/api/v1/me") url.searchParams.set("mock", "ops");
      const res = await fetch(url);
      await route.fulfill({
        status: res.status,
        headers: Object.fromEntries(res.headers),
        body: await res.text(),
      });
    });
});
const status = JSON.parse(
  readFileSync("../contracts/mock/create_report_201.json", "utf8"),
).status_path;
for (const [name, path, ready] of [
  ["home", "/", "figure .phone img"],
  ["report", "/r/h3Nc8sYd1QeK6uWa", "textarea"],
  ["status", status, ".steps"],
  ["ops", "/ops", ".zone"],
])
  for (const width of [390, 1440])
    test(`느린 4G ${name} ${width}`, async ({ page: p }) => {
      await p.setViewportSize({ width, height: width === 390 ? 844 : 789 });
      const cdp = await p.context().newCDPSession(p);
      await cdp.send("Network.enable");
      await cdp.send("Network.setCacheDisabled", { cacheDisabled: true });
      await cdp.send("Network.emulateNetworkConditions", {
        offline: false,
        latency: 150,
        downloadThroughput: 1600000 / 8,
        uploadThroughput: 750000 / 8,
        connectionType: "cellular4g",
      });
      await p.addInitScript(() => {
        let cls = 0,
          start = 0,
          last = 0,
          sum = 0;
        const metrics = { cls: 0, lcp: 0, shift: "", element: "" };
        Object.assign(window, { metrics });
        new PerformanceObserver((list) => {
          for (const e of list.getEntries() as (PerformanceEntry & {
            hadRecentInput: boolean;
            value: number;
            sources: { node: HTMLElement }[];
          })[]) {
            if (e.hadRecentInput) continue;
            if (e.startTime - last > 1000 || e.startTime - start > 5000) {
              start = e.startTime;
              sum = 0;
            }
            last = e.startTime;
            sum += e.value;
            if (e.value > 0.02)
              metrics.shift +=
                e.sources
                  .map((x) => x.node?.className ?? x.node?.nodeName)
                  .join(",") + ";";
            cls = Math.max(cls, sum);
            metrics.cls = cls;
          }
        }).observe({ type: "layout-shift", buffered: true });
        new PerformanceObserver((list) => {
          for (const e of list.getEntries()) {
            metrics.lcp = e.startTime;
            metrics.element = (e as PerformanceEntry & { element: HTMLElement })
              .element?.nodeName;
          }
        }).observe({ type: "largest-contentful-paint", buffered: true });
      });
      await p.goto(path);
      await p.locator(ready).first().waitFor({ timeout: 30000 });
      await p.evaluate(() => document.fonts.ready);
      await p.waitForTimeout(1800);
      const metrics = await p.evaluate(
        () =>
          (window as Window & { metrics?: { cls: number; lcp: number } })
            .metrics!,
      );
      console.log("로컬 목 Slow 4G", name, width, metrics);
      expect(metrics.cls).toBeLessThanOrEqual(0.1);
      if (name === "home" || (shipping && name !== "ops")) {
        expect(metrics.lcp).toBeGreaterThan(0);
        expect(metrics.lcp).toBeLessThanOrEqual(2500);
      }
    });
