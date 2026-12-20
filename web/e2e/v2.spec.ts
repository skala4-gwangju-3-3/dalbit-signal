import { test, expect } from "@playwright/test";

test("V2-07 운영 화면: 내부 호출이 전부 실패면 표 위에 경고 한 줄과 정리 실패 표시", async ({ page: p }) => {
  await p.goto("/ops/system?mock=cron_401");
  const line = p.getByTestId("cron-http");
  await expect(line).toContainText("최근 15분 내부 호출 6건 중 성공 0건");
  await expect(line).toHaveClass(/warn/);
  await expect(p.getByText("체험 데이터 정리 실패 표시가 남아 있음")).toBeVisible();
  await expect(p.getByText("예약 실행 기록 정리")).toBeVisible();
});
test("V2-07 기본 목: 요약은 경고가 아니다", async ({ page: p }) => {
  await p.goto("/ops/system");
  const line = p.getByTestId("cron-http");
  await expect(line).toContainText("최근 15분 내부 호출 6건 중 성공 6건");
  await expect(line).not.toHaveClass(/warn/);
  await expect(p.getByText("체험 데이터 정리 실패 표시가 남아 있음")).toHaveCount(0);
});
test("V2-04 외국어 시민: 접수 중지 409는 번역 문구와 112·119, '다시 보내기' 없음", async ({ browser }) => {
  const ctx = await browser.newContext({ locale: "en-US" });
  const p = await ctx.newPage();
  await p.goto("/r/h3Nc8sYd1QeK6uWa?mock=closed_send");
  await p.getByLabel(/Report|Description|What/i).first().fill("The street light near the exit keeps flickering at night.");
  await p.getByRole("button", { name: "Send", exact: true }).click();
  await expect(p.locator(".problem")).toContainText("not accepting reports");
  await expect(p.locator(".problem")).not.toContainText(/try again/i);
  await expect(p.getByRole("button", { name: "Send again" })).toHaveCount(0);
  await expect(p.locator("a[href='tel:112']")).toHaveCount(1);
  await ctx.close();
});
