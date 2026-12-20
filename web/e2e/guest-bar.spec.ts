import { test, expect } from "@playwright/test";

// 둘러보기 띠는 모든 폭에서 한 줄이고, 직원 로그인·중복 계정 표시가 없다.
for (const width of [375, 390, 1440]) {
  test(`둘러보기 띠는 한 줄이다 ${width}`, async ({ page: p }) => {
    await p.setViewportSize({ width, height: 844 });
    await p.goto("/guest?role=duty");
    const bar = p.locator(".guest-bar");
    await expect(bar).toContainText("데모 체험");
    await expect(bar).toContainText("상생지원단 화면");
    await expect(bar.getByRole("button", { name: "직원 로그인" })).toHaveCount(0);
    await expect(p.getByRole("button", { name: "로그아웃" })).toHaveCount(0);
    await expect(p.getByText("둘러보기(보기 전용)")).toHaveCount(0);
    expect((await bar.boundingBox())!.height).toBeLessThan(50);
    // 서버가 그린 단추는 화면이 살아난 뒤에 눌린다.
    await p.waitForLoadState("networkidle");
    await p.waitForTimeout(1500);
    await bar.getByRole("button", { name: "역할 바꾸기" }).click();
    await expect(p).toHaveURL(/\/guest$/);
    await p.goto("/guest?role=ops");
    await p.waitForLoadState("networkidle");
    await p.waitForTimeout(1500);
    await p.locator(".guest-bar").getByRole("button", { name: "처음으로" }).click();
    await expect(p).toHaveURL(/\/$/);
  });
}

test("me_failure_does_not_replace_staff_session", async ({ page: p }) => {
  // 직원 여부를 확인하지 못했다(네트워크 오류): 확인 없이 세션을 바꾸면 안 된다.
  await p.route("**/api/v1/me", (r) => r.abort("failed"));
  await p.goto("/guest?role=ops");
  await expect(
    p.getByRole("heading", { name: "직원 계정으로 로그인돼 있을 수 있어요" }),
  ).toBeVisible();
  await p.waitForTimeout(1000);
  await expect(p.locator(".guest-bar")).toHaveCount(0);
  await expect(p.getByRole("link", { name: "내 화면으로 돌아가기" })).toBeVisible();
  await p.getByRole("button", { name: "로그인 풀고 둘러보기" }).click();
  await expect(p.locator(".guest-bar")).toContainText("데모 체험");
});
