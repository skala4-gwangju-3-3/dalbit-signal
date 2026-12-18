import { test, expect } from "@playwright/test";
// 이슈 #19: 지자체 이관 뒤에도 '내 민원' 화면이 새로 읽어 최종 회신을 보여 준다(목 모드).
const id = "0c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e01";
test("지자체 이관 뒤 열어 둔 화면에 새로고침 없이 최종 회신이 뜬다", async ({
  page: p,
}) => {
  await p.goto("/s/SS2-K7QM?t=3f9a1c0e7b2d4a6f8e1c5b3a9d7f2e40");
  await expect(p.locator(".steps")).toBeVisible();
  const post = (path: string, body: object) =>
    p.evaluate(
      ([u, b]) =>
        fetch(u as string, {
          method: "POST",
          headers: {
            "content-type": "application/json",
            "X-Requested-With": "dalbit-web",
          },
          body: JSON.stringify(b),
        }).then((r) => r.status),
      [`/api/v1${path}`, body] as const,
    );
  expect(await post(`/reports/${id}/escalate`, { reason: "24시간 초과" })).toBe(
    200,
  );
  await p.reload();
  await expect(p.getByText("지자체 이관 목록에 올렸어요")).toBeVisible();
  await expect(
    p.getByText("지자체 이관 뒤에도 상생지원단 회신이 오면 이 화면에 보여요"),
  ).toBeVisible();
  await expect(p.getByText("회신이 왔습니다")).toHaveCount(0);
  // 화면은 그대로 두고, 상생지원단이 최종 회신을 승인한다
  expect(
    await post(`/reports/${id}/reply`, {
      text: "현장을 확인해 조치했습니다.",
      kind: "final",
    }),
  ).toBe(200);
  await expect(p.getByText("회신이 왔습니다")).toBeVisible({ timeout: 15000 });
  await expect(p.getByText("현장을 확인해 조치했습니다.")).toBeVisible();
});
