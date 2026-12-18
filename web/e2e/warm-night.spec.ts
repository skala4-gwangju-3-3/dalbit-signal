import { test, expect } from "@playwright/test";

// 겨울에도 노랑·빨강 화면에 닿는 길: 오늘 밤 민원 위험도 → 운영 둘러보기 → 따뜻한 금요일 밤 가정. 누를 때만 바뀌고 저장하지 않는다.
test("따뜻한 금요일 밤 가정으로 보기: /signal에서 눌러 가면 노랑·빨강과 가정값 표시가 보인다", async ({
  page: p,
}) => {
  const writes: string[] = [];
  p.on("request", (r) => {
    if (!["GET", "HEAD"].includes(r.method()) && !r.url().includes("/auth/guest"))
      writes.push(r.method() + " " + r.url());
  });
  await p.goto("/signal");
  await p.getByRole("link", { name: /따뜻한 금요일 밤\(붐빔·20℃\) 가정으로 보기/ }).click();
  await expect(p).toHaveURL(/\/ops\/signal/);
  const warm = p.getByRole("button", { name: "따뜻한 금요일 밤(붐빔·20℃)으로 보기" });
  await expect(warm).toBeVisible();
  // 저절로 켜지지 않는다.
  await expect(p.locator(".signal-info")).not.toContainText("가정값");
  await expect(p.locator(".warm-note")).toHaveCount(0);
  await warm.click();
  await expect(p.locator(".signal-info")).toContainText("가정값");
  await expect(p.locator(".warm-note")).toContainText("가정값 · 실제 예보 아님");
  await expect(p.locator(".warm-note").getByRole("link", { name: /할 일 보기/ })).toHaveAttribute("href", "/guest?role=merchant");
  await expect(p.locator(".hatch")).toBeVisible();
  await expect(p.locator(".cell.red, .cell.yellow").first()).toBeVisible();
  await p.getByRole("button", { name: "가정 끄기" }).click();
  await expect(p.locator(".hatch")).toHaveCount(0);
  expect(writes).toEqual([]);
});
