import { test, expect } from "@playwright/test";
test("개발용 구성 요소", async ({ page }) => {
  await page.goto("/_dev/components");
  await expect(page.getByRole("heading", { name: "구성 요소" })).toBeVisible();
  await page.getByText("상세", { exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
});
for (const scenario of ["timeout", "failure"])
  test(`카카오 SDK ${scenario} 대체 목록`, async ({ page }) => {
    let attempted = false;
    await page.context().route("https://dapi.kakao.com/**", async (route) => {
      attempted = true;
      if (scenario === "timeout") await new Promise((r) => setTimeout(r, 5600));
      await route.fulfill({
        contentType: "application/javascript",
        body: "/* deliberately unavailable in this test */",
      });
    });
    await page.goto("/ops", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByText("지도 대신 구역 목록을 보여 드립니다."),
    ).toBeVisible({ timeout: 16000 });
    expect(attempted).toBe(true);
    await page.locator(".zone").first().click();
    await expect(page.getByText("신고가 없습니다")).toBeVisible();
  });
