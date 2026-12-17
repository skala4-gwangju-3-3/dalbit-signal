import { expect, test } from "@playwright/test";

const names = ["성수카페거리", "건대입구역", "사당역", "가로수길", "창동 신경제 중심지"];

test("로그인 없이 첫 화면에서 오늘 밤 신호와 체험을 연다", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("달빛신호등 · 오늘 밤 신호와 주민 신고 회신");
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.request().isNavigationRequest() && new URL(r.url()).pathname === "/signal"),
    page.getByRole("link", { name: "오늘 밤 신호 보기" }).click(),
  ]);
  expect(response.status()).toBe(200);
  await expect(page).toHaveTitle("오늘 밤 신호 · 달빛신호등");
  const rows = page.locator("table tbody");
  await expect(rows).toHaveCount(names.length);
  for (const [i, name] of names.entries()) {
    await expect(rows.nth(i).locator("th")).toContainText(name);
    await expect(rows.nth(i).locator("tr:first-child td")).toHaveCount(9);
  }
  for (const width of [360, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    for (const row of await rows.all()) {
      const cells = row.locator("tr:first-child td");
      const rects = await cells.evaluateAll((nodes) => nodes.map((n) => n.getBoundingClientRect()));
      expect(rects.every((r) => r.width > 0 && r.top === rects[0].top && r.left >= 0 && r.right <= width)).toBe(true);
    }
  }
  await page.getByRole("link", { name: "처음 화면" }).click();
  await page.getByRole("link", { name: "신고부터 회신까지 체험" }).click();
  await expect(page).toHaveURL(/\/try$/);
  await expect(page.getByText("연습용 체험입니다. 여기서는 낱말 규칙으로 분류하고 기본 문안으로 답합니다. 실제 서비스는 AI가 분류하고 당번이 확인한 답이 갑니다.")).toBeVisible();
  await expect(page.getByText("이름·전화번호는 쓰지 마세요. 급한 위험은 112·119로 연락하세요.")).toBeVisible();
  await page.goto("/login");
  await page.getByRole("link", { name: "← 처음 화면" }).click();
  await expect(page).toHaveURL("/");
});
