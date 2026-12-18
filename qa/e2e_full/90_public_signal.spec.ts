import { expect, test } from "@playwright/test";

const names = ["성수카페거리", "건대입구역", "사당역", "가로수길", "창동 신경제 중심지"];

test("로그인 없이 첫 화면에서 오늘 밤 신호와 체험을 연다", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("달빛신호등 · 서울 야장 주변의 불편 예보와 민원 회신");
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.request().isNavigationRequest() && new URL(r.url()).pathname === "/signal"),
    page.getByRole("link", { name: "오늘 밤 신호", exact: true }).first().click(),
  ]);
  expect(response.status()).toBe(200);
  await expect(page).toHaveTitle("오늘 밤 신호 · 달빛신호등");
  await expect(page.getByText("상권 안에 구역이 여럿이면 가장 높은 값을 보여 줍니다.")).toBeVisible();
  await expect(page.getByText("소음 센서가 없는 구역은 소음을 빼고 인구·주거 비중을 다시 나눕니다. 인구 예측이 없는 시각은 모아 둔 같은 요일·시각 기록을 씁니다.")).toBeVisible();
  await expect(page.getByText("오후 3시에 고정한 예보가 노랑·빨강이면 주택가와 맞닿은 가게에 장사 전 할 일(예: 야외석 22시 정리, 통행로 확보 확인)이 갑니다. 이 화면은 지금 다시 계산한 값이라 예보와 다를 수 있습니다.")).toBeVisible();
  // 상권 칸 표만 센다(달빛야장 인구 기준 표는 칸이 12개가 아니다). 스위치 켬이면 1기 6곳 표가 앞에 더해진다.
  const rows = page.locator("table tbody").filter({ has: page.locator("tr:first-child td:nth-child(12)") });
  for (const name of names) {
    const one = rows.filter({ has: page.locator("th", { hasText: name }) });
    await expect(one.first()).toBeAttached();
    expect(await one.count(), name).toBeGreaterThanOrEqual(1); // 켬이면 1기 표 이름에도 상권 이름이 들어갈 수 있다
    await expect(one.first().locator("tr:first-child td")).toHaveCount(12);
  }
  for (const width of [360, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    for (const row of await rows.all()) {
      const cells = row.locator("tr:first-child td");
      const rects = await cells.evaluateAll((nodes) => nodes.map((n) => n.getBoundingClientRect()));
      // 720px 미만은 6칸씩 두 줄(18~23시, 0~5시), 넓은 화면은 한 줄
      const lines = new Set(rects.map((r) => r.top)).size;
      expect(lines).toBeLessThanOrEqual(width < 720 ? 2 : 1);
      expect(rects.every((r) => r.width > 0 && r.left >= 0 && r.right <= width)).toBe(true);
    }
  }
  await page.getByRole("link", { name: "처음 화면", exact: true }).click();
  await page.getByRole("link", { name: /3분 둘러보기/ }).click();
  await expect(page).toHaveURL(/\/try$/);
  await expect(page.getByText("연습용 체험입니다. 여기서는 간단한 규칙으로 분류하고 기본 문안으로 회신합니다. 실제 서비스는 AI가 분류하고 처리반이 확인한 회신이 갑니다. 보낸 글은 연습 기록으로 저장되고 실제 가게로 가지 않습니다.")).toBeVisible();
  await expect(page.getByText("이름·전화번호는 쓰지 마세요. 급한 위험은 112·119로 연락하세요.")).toBeVisible();
  await page.goto("/login");
  await page.getByRole("link", { name: "← 처음 화면" }).click();
  await expect(page).toHaveURL("/");
});
