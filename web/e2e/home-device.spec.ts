import { expect, test } from "@playwright/test";

for (const reducedMotion of ["reduce", "no-preference"] as const) {
  test(`홈 기기: 두 화면은 직접 선택할 때만 전환한다 (${reducedMotion})`, async ({ page }) => {
    await page.clock.install();
    await page.emulateMedia({ reducedMotion });
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    const figure = page.locator(".shots");
    const current = figure.locator("button[aria-current=step]");
    const tablet = figure.locator(".tablet img:not([aria-hidden])");
    const phone = figure.locator(".phone img:not([aria-hidden])");
    const steps = [
      ["1단계: 오늘 밤 신호", "forecast-small", "signal-small"],
      ["2단계: QR 민원 접수", "ops", "report"],
      ["3단계: 처리반 회신", "detail", "duty"],
    ];
    await expect(current).toBeEnabled();
    for (const [label, wide, narrow] of steps) {
      if (label !== steps[0][0]) await figure.getByRole("button", { name: label }).click();
      await page.mouse.move(0, 0);
      await page.locator(".top .quiet").focus();
      await page.clock.fastForward(6100);
      await expect(current).toHaveAccessibleName(label);
      await expect(tablet).toHaveAttribute("src", `/device/${wide}.webp`);
      await expect(phone).toHaveAttribute("src", `/device/${narrow}.webp`);
      await expect(tablet).toHaveCSS("opacity", "1");
      await expect(phone).toHaveCSS("opacity", "1");
      await expect(phone).toHaveCSS("transition-delay", reducedMotion === "reduce" ? "0s" : "0.12s");
      await expect(tablet).toHaveCSS("transition-delay", /^0s(, 0s)*$/);
    }
  });
}

test("홈 기기: 체험과 미리보기가 첫 화면에 들어오고 도움말과 겹치지 않는다", async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [[1440, 900], [1280, 800], [1024, 768], [390, 844], [375, 812]]) {
    await page.setViewportSize({ width, height });
    for (const selector of ["h1", ".actions", ".devices", ".device-steps", "figcaption"]) {
      await expect(page.locator(selector)).toBeInViewport({ ratio: 1 });
    }
    const crowded = await page.evaluate(() => {
      const help = document.querySelector(".guide-fab")!.getBoundingClientRect();
      return Array.from(document.querySelectorAll(".device-steps button")).some((el) => {
        const r = el.getBoundingClientRect();
        const label = document.createRange();
        label.selectNodeContents(el);
        return label.getClientRects().length > 1 ||
          (r.right > help.left && r.bottom > help.top && r.top < help.bottom);
      });
    });
    expect(crowded).toBe(false);
  }
});
