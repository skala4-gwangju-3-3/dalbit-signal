// Run on localhost:3000 with mock data and a real Kakao key (dev or mock build).
import assert from "node:assert/strict";
import { chromium } from "@playwright/test";

const browser = await chromium.launch();
try {
  for (const [width, height] of [
    [1440, 789],
    [1280, 720],
    [390, 844],
  ]) {
    const page = await browser.newPage({
      viewport: { width, height },
      isMobile: width === 390,
      hasTouch: width === 390,
      locale: "ko-KR",
    });
    await page.addInitScript(() => {
      const original = window.eval;
      const violations = [];
      document.addEventListener("securitypolicyviolation", (event) => {
        violations.push(event.effectiveDirective);
      });
      window.mapSecurity = () => ({
        restored: window.eval === original,
        violations,
      });
    });
    if (width === 1440) {
      // Start outside the zones: Kakao leaves overlays detached until fit bounds.
      await page.addInitScript(() => {
        const fetch = window.fetch;
        window.fetch = async (...args) => {
          const response = await fetch(...args);
          if (!String(args[0].url ?? args[0]).endsWith("/areas"))
            return response;
          const data = await response.json();
          data.areas[0].center.lng += 0.2;
          return Response.json(data);
        };
      });
      await page.context().route("https://dapi.kakao.com/**", async (route) => {
        await page.locator(".record.zone .light").nth(3).waitFor();
        await route.continue();
      });
    }
    // Reset unmounts the panel. Hold the SDK until its original owner is gone.
    const release = Promise.withResolvers();
    if (width === 390) {
      await page.context().route("https://dapi.kakao.com/**", async (route) => {
        await release.promise;
        await route.continue();
      });
    }
    const response = await page.goto("http://localhost:3000/ops?mock=large", {
      waitUntil: "domcontentloaded",
    });
    const policy = response.headers()["content-security-policy"];
    assert.ok(policy);
    const reports = async () => {
      if (width < 1200) {
        await page.locator("article").nth(19).waitFor();
        assert.equal(await page.locator("article").count(), 20);
        for (let i = 20; i < 200; i += 20)
          await page.locator(".load-more").click();
        await page.evaluate(() => window.scrollTo(0, 0));
      }
      await page.locator("article").nth(199).waitFor();
    };
    await reports();
    const map = page.getByRole("region", { name: "구역 지도" });
    if (width === 390) {
      // Playwright's page.evaluate itself uses eval while the guard is active.
      const cdp = await page.context().newCDPSession(page);
      const read = async (expression) =>
        (await cdp.send("Runtime.evaluate", { expression })).result.value;
      assert.equal(
        await read("navigator.serviceWorker.controller?.scriptURL"),
        "http://localhost:3000/mockServiceWorker.js",
      );
      await page
        .locator('script[src^="https://dapi.kakao.com/"]')
        .waitFor({ state: "attached", timeout: 4000 });
      if (!policy.includes("unsafe-eval"))
        assert.equal(await read("window.mapSecurity().restored"), false);
      await read("window.firstGuard = window.eval");
      await page.locator(".more summary").tap();
      await page.getByRole("button", { name: "시험 자료 초기화" }).tap();
      await page
        .getByRole("dialog")
        .getByRole("button", { name: "확인" })
        .tap();
      await page.getByText(/초기화 완료 ·/).waitFor();
      await reports();
      assert.ok(await read("window.firstGuard === window.eval"));
      release.resolve();
    }
    await map.locator("button.pin").nth(3).waitFor({ timeout: 10000 });
    await page.locator(".record.zone .light").nth(3).waitFor();
    await page.waitForFunction(() =>
      [...document.querySelectorAll(".map img")].some(
        (i) => i.naturalWidth >= 128,
      ),
    );
    assert.equal(await map.locator(".map-dot").count(), 0);
    await page.locator(".map-key input").first().check();
    await page.locator(".map-key input").last().check();
    await map.locator(".map-dot.shop").first().waitFor();
    await map.locator(".map-dot.sensor").first().waitFor();
    await page.evaluate(() => document.fonts.ready);
    await page.evaluate(
      () =>
        new Promise((r) =>
          requestAnimationFrame(() => requestAnimationFrame(r)),
        ),
    );
    const result = await map.evaluate((el) => {
      const view = el.getBoundingClientRect();
      const zones = [...document.querySelectorAll(".record.zone")];
      const pins = [...el.querySelectorAll(".pin")];
      const labels = pins.filter((p) => p.textContent.trim());
      const paths = [...el.querySelectorAll("svg path")];
      // The new cutout covers the entire viewport and intentionally extends past it.
      const mask = paths.filter(
        (p) =>
          getComputedStyle(p).fill === "rgb(255, 255, 255)" &&
          Number(getComputedStyle(p).fillOpacity) === 0.55,
      );
      const polygons = paths.filter((p) => !mask.includes(p));
      const fills = polygons.map((p) => getComputedStyle(p).fill);

      function overlaps(nodes) {
        const rects = nodes.map((node) => node.getBoundingClientRect());
        let count = 0;
        for (const [i, a] of rects.entries()) {
          for (const b of rects.slice(i + 1)) {
            if (a.left >= b.right || b.left >= a.right) continue;
            if (a.top < b.bottom && b.top < a.bottom) count++;
          }
        }
        return count;
      }
      const doc = document.documentElement;
      return {
        viewport: [innerWidth, innerHeight],
        docHeight: doc.scrollHeight,
        overflowX: doc.scrollWidth - doc.clientWidth,
        mapTop: Math.round(view.top),
        firstReport: Math.round(
          document.querySelector("article").getBoundingClientRect().top,
        ),
        pins: pins.length,
        labels: labels.length,
        labelOverlaps: overlaps(labels),
        pinOverlaps: overlaps(pins),
        masks: mask.length,
        polygons: polygons.length,
        greenPins: labels.filter((p) => p.classList.contains("green")).length,
        greenFills: fills.filter((fill) => fill === "rgb(31, 157, 85)").length,
        defaultRed: fills.filter((fill) => fill === "rgb(241, 0, 0)").length,
        outside: [...labels, ...polygons].filter((node) => {
          const r = node.getBoundingClientRect();
          return (
            !r.width ||
            !r.height ||
            r.top < view.top ||
            r.bottom > view.bottom ||
            r.left < view.left ||
            r.right > view.right
          );
        }).length,
        zones: zones.length,
        zoneOverlaps: overlaps(zones),
        clipped: [...zones, ...labels].filter(
          (n) =>
            n.scrollHeight > n.clientHeight || n.scrollWidth > n.clientWidth,
        ).length,
      };
    });
    console.log(JSON.stringify(result));
    assert.deepEqual(await page.evaluate(() => window.mapSecurity()), {
      restored: true,
      violations: [],
    });
    assert.equal(result.masks, 1);
    assert.equal(result.labels, 4);
    assert.equal(result.defaultRed, 0);
    assert.equal(result.greenPins, 4);
    assert.equal(result.greenFills, result.greenPins);
    assert.equal(result.zones, 4);
    assert.ok(result.polygons >= 5 && result.pins > result.labels);
    for (const key of [
      "overflowX",
      "labelOverlaps",
      "pinOverlaps",
      "outside",
      "zoneOverlaps",
      "clipped",
    ])
      assert.equal(result[key], 0, key);
    if (width >= 1200) assert.equal(result.docHeight, height);
    else
      assert.ok(result.mapTop < height && result.mapTop < result.firstReport);
    const label = map.locator("button.pin").first();
    if (width === 390) await label.tap();
    else await label.press("Enter");
    await page.locator('.zone[aria-pressed="true"]').waitFor();
    await page.close();
  }
} finally {
  await browser.close();
}
