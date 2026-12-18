import { test, expect } from "@playwright/test";

// 노랑·빨강 화면에 닿는 길: 오늘 밤 민원 위험도 → 운영 둘러보기 → 비 오는 밤 가정. 누를 때만 바뀌고 저장하지 않는다.
test("비 오는 밤 가정으로 보기: /signal에서 눌러 가면 노랑·빨강과 가정값 표시가 보인다", async ({
  page: p,
}) => {
  const writes: string[] = [];
  p.on("request", (r) => {
    if (!["GET", "HEAD"].includes(r.method()) && !r.url().includes("/auth/guest"))
      writes.push(r.method() + " " + r.url());
  });
  await p.goto("/signal");
  await p.getByRole("link", { name: /비 오는 밤\(붐빔·비 ×0\.9\) 가정으로 보기/ }).click();
  await expect(p).toHaveURL(/\/ops\/signal/);
  const warm = p.getByRole("button", { name: "비 오는 밤(붐빔·비 ×0.9)으로 보기" });
  await expect(warm).toBeVisible();
  // 저절로 켜지지 않는다.
  await expect(p.locator(".signal-info")).not.toContainText("가정값");
  await expect(p.locator(".warm-note")).toHaveCount(0);
  await warm.click();
  await expect(p.locator(".signal-info")).toContainText("가정값");
  await expect(p.locator(".warm-note")).toContainText("가정값 · 실제 예보 아님");
  // 직원 화면 안에서 둘러보기(/guest)로 가면 직원 로그인이 풀린다. 링크를 두지 않는다.
  await expect(p.locator('.warm-note a[href^="/guest"]')).toHaveCount(0);
  await expect(p.locator(".hatch")).toBeVisible();
  await expect(p.locator(".cell.red, .cell.yellow").first()).toBeVisible();
  await p.getByRole("button", { name: "가정 끄기" }).click();
  await expect(p.locator(".hatch")).toHaveCount(0);
  expect(writes).toEqual([]);
});
