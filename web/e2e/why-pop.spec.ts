import { test, expect } from "@playwright/test";

for (const name of ["자료 출처 안내", "가상 민원 안내", "구역 경계 안내"]) {
  test(`ⓘ ${name}: 바깥 누르기·Esc로 닫히고 포커스가 ⓘ로 돌아온다`, async ({ page }) => {
    await page.goto("/ops");
    const info = page.locator(`summary[aria-label='${name}']`).first();
    const box = info.locator("xpath=..").locator("> :not(summary)");
    await expect(info).toBeVisible();
    await info.click();
    await expect(box).toBeVisible();
    await expect(info).toHaveAttribute("aria-expanded", "true");
    await box.click();
    await expect(box).toBeVisible();
    await page.mouse.click(2, 300);
    await expect(box).toBeHidden();
    await expect(info).toHaveAttribute("aria-expanded", "false");
    await info.click();
    await expect(box).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(box).toBeHidden();
    await expect(info).toBeFocused();
  });
}

test("다른 ⓘ를 열면 앞의 것이 닫힌다", async ({ page }) => {
  await page.goto("/ops");
  const a = page.locator("summary[aria-label='자료 출처 안내']");
  const b = page.locator("summary[aria-label='구역 경계 안내']");
  await a.click();
  await expect(a.locator("xpath=..")).toHaveJSProperty("open", true);
  await b.click();
  await expect(b.locator("xpath=..")).toHaveJSProperty("open", true);
  await expect(a.locator("xpath=..")).toHaveJSProperty("open", false);
});
