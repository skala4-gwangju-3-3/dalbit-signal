import { expect, test } from "@playwright/test";

test("홈 기기: 동작 줄이기에서는 자동 전환 없이 선택한 화면을 유지한다", async ({ page }) => {
  await page.clock.install();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  const figure = page.locator(".shots");
  const current = figure.locator("button[aria-current=step]");
  const image = figure.locator(".phone img:not([aria-hidden])");
  await expect(current).toBeVisible();
  await expect(figure).toBeInViewport();
  await page.clock.fastForward(6100);
  await expect(current).toHaveAccessibleName("1단계: 주민 민원");
  await expect(image).toHaveAttribute("src", "/device/report-small.webp");
  await figure.getByRole("button", { name: "2단계: 처리반 회신" }).click();
  await page.mouse.move(0, 0);
  await page.locator(".top .quiet").focus();
  await page.clock.fastForward(6100);
  await expect(current).toHaveAccessibleName("2단계: 처리반 회신");
  await expect(image).toHaveAttribute("src", "/device/duty.webp");
  await expect(image).toHaveCSS("opacity", "1");
  await expect(image).toHaveJSProperty("naturalWidth", 780);
});
