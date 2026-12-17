import assert from "node:assert/strict";
import { join } from "node:path";
import { measure } from "./measure-ui.mjs";

export async function checkSelect(page, label, name, widths, out, rows) {
  const control = page.getByRole("combobox", { name: label, exact: true });
  const list = page.getByRole("listbox", { name: label });
  for (const width of widths) {
    await page.setViewportSize({ width, height: width === 360 ? 640 : 800 });
    await control.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await page.evaluate(() => document.fonts.ready);
    await control.click();
    await list.waitFor();
    const result = await page.evaluate(measure);
    const a = await control.boundingBox(),
      b = await list.boundingBox();
    const gap = b.y >= a.y ? b.y - a.y - a.height : a.y - b.y - b.height;
    const bad = await list
      .getByRole("option")
      .evaluateAll((items) =>
        items.some(
          (el) =>
            el.offsetHeight !== (matchMedia("(max-width:1199px), (any-pointer:coarse)").matches ? 44 : 32) ||
            el.scrollWidth > el.clientWidth,
        ),
      );
    if (
      bad ||
      gap < 4 ||
      gap > 8 ||
      Math.abs(a.x - b.x) > 1 ||
      b.width < a.width - 1 ||
      (width <= 640 && Math.abs(b.width - a.width) > 1) ||
      b.x < 0 ||
      b.y < 0 ||
      b.x + b.width > width ||
      b.y + b.height > page.viewportSize().height ||
      b.height > 320
    )
      result.issues.push({ type: "dropdown", a, b, bad });
    const file = `${name}-${width}.png`;
    await page.screenshot({ path: join(out, file) });
    rows.push({ name, width, file, gap, dx: a.x - b.x, ...result });
    await page.keyboard.press("Escape");
    await list.waitFor({ state: "hidden" });
    assert(await control.evaluate((el) => el === document.activeElement));
    await control.click();
    await list.waitFor();
    const outside = await page.evaluate(() => {
      const root = document.querySelector("dialog[open]") || document;
      const h = root.querySelector("h1,h2,h3")?.getBoundingClientRect();
      return h && h.top >= 0 && h.bottom <= innerHeight
        ? [h.left + 1, h.top + 1]
        : [1, 1];
    });
    await page.mouse.click(...outside);
    await list.waitFor({ state: "hidden" });
    assert(await control.evaluate((el) => el === document.activeElement));
    await control.click();
    await page.keyboard.press("End");
    await page.keyboard.press("Home");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowUp");
    assert.equal(
      await control.getAttribute("aria-activedescendant"),
      await list.getByRole("option").first().getAttribute("id"),
    );
    await page.keyboard.press("Escape");
    if (await control.evaluate((el) => !!el.form)) {
      const old = await control.getAttribute("data-value");
      await control.click();
      const other = list.locator('[aria-selected="false"]').first();
      const value = await other.getAttribute("data-value");
      await other.click();
      assert.equal(
        await control.evaluate((el) => {
          const input = el.previousElementSibling;
          return new FormData(el.form).get(input.name);
        }),
        value,
      );
      await control.click();
      await list.locator(`[data-value="${old}"]`).click();
      assert.equal(await control.getAttribute("data-value"), old);
    }
  }
}

export async function desktop(page, name, out, rows) {
  for (const [width, height] of [
    [1280, 720],
    [1366, 720],
    [1440, 800],
    [1440, 789],
  ]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(350);
    const result = await page.evaluate(measure);
    const layout = await page.evaluate(() => {
      const issues = [],
        panels = [];
      const overflow = document.documentElement.scrollHeight - innerHeight;
      if (overflow > 0) issues.push({ type: "desktop-y", overflow });
      const matrix = document.querySelector(".matrix"),
        basis = document.querySelector(".basis");
      const bottomDelta = matrix && basis
        ? matrix.getBoundingClientRect().bottom - basis.getBoundingClientRect().bottom
        : null;
      if (bottomDelta !== null && Math.abs(bottomDelta) > 1)
        issues.push({ type: "signal-bottom", bottomDelta });
      for (const chart of document.querySelectorAll(
        ".metrics .bars:not(.categories)",
      )) {
        // Each hour has a slot, but only positive counts render an SVG.
        const slots = [...chart.querySelectorAll(":scope > div[role=img]")];
        const bars = [...chart.querySelectorAll(":scope > div > svg")];
        if (
          slots.length !== 24 ||
          new Set(slots.map((c) => c.getBoundingClientRect().top)).size !== 1 ||
          new Set(slots.map((c) => c.getBoundingClientRect().left)).size !== 24 ||
          new Set(bars.map((c) => c.getBoundingClientRect().bottom)).size > 1
        )
          issues.push({ type: "hour-rows" });
      }
      for (const panel of document.querySelectorAll(".area-panel,.metrics")) {
        const box = panel.getBoundingClientRect();
        const delta = panel.scrollHeight - panel.clientHeight;
        panels.push(delta);
        if (delta > 0 || box.bottom > innerHeight)
          issues.push({ type: "panel-y", delta });
        for (const child of panel.querySelectorAll("*")) {
          if (
            !child.getClientRects().length ||
            (child.closest(
              ".sr-only,dialog,details:not([open]) > :not(summary),.map :not(button.pin)",
            ) &&
              !child.matches("button.pin"))
          )
            continue;
          const r = child.getBoundingClientRect();
          if (
            r.top < box.top - 1 ||
            r.bottom > box.bottom + 1 ||
            r.left < box.left - 1 ||
            r.right > box.right + 1
          )
            issues.push({
              type: "panel-child",
              at: child.tagName + "." + child.className,
            });
        }
      }
      for (const el of document.querySelectorAll(
        ".panels > :first-child,.report-scroll,.basis,.matrix,.compare,.system-tables .card,.table-scroll",
      )) {
        for (const [key, range] of [
          ["scrollTop", el.scrollHeight - el.clientHeight],
          ["scrollLeft", el.scrollWidth - el.clientWidth],
        ]) {
          if (range <= 1) continue;
          const before = el[key];
          el[key] = range;
          if (
            Math.abs(el[key] - range) > 1 ||
            !/auto|scroll/.test(
              getComputedStyle(el)[
                key === "scrollTop" ? "overflowY" : "overflowX"
              ],
            )
          )
            issues.push({ type: "unreachable", key, range });
          el[key] = before;
        }
      }
      return { issues, panels, overflow, bottomDelta };
    });
    result.issues.push(...layout.issues);
    const file = `desktop-${name}-${width}x${height}.png`;
    await page.screenshot({ path: join(out, file) });
    rows.push({
      name: "desktop-" + name,
      width,
      height,
      file,
      ...result,
      layout,
    });
  }
}