import { test, expect } from "@playwright/test";
test("개발용 구성 요소", async ({ page }) => {
  await page.goto("/_dev/components");
  await expect(page.getByRole("heading", { name: "구성 요소" })).toBeVisible();
  await page.getByText("상세", { exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
});
test("알림 본문·버튼과 뒤 알림 퇴장 시간", async ({ page }) => {
  await page.goto("/_dev/components");
  const notify = page.getByRole("button", { name: "알림", exact: true });
  await notify.click();
  await notify.click();
  const toaster = page.locator("[data-sonner-toaster]");
  await expect(toaster.locator("[data-sonner-toast]")).toHaveCount(2);
  for (const reducedMotion of ["no-preference", "reduce"] as const) {
    await page.emulateMedia({ reducedMotion });
    const durations = await toaster.evaluate((el) => {
      // Probe the library's short-lived exit state and optional action/icon styles.
      const back = el.querySelector<HTMLElement>('[data-front="false"]')!;
      const probe = back.cloneNode(true) as HTMLElement;
      probe.dataset.removed = "true";
      const button = document.createElement("button");
      button.dataset.button = "true";
      const icon = document.createElement("span");
      icon.dataset.icon = "true";
      probe.dataset.promise = "true";
      icon.append(
        document.createElementNS("http://www.w3.org/2000/svg", "svg"),
      );
      probe.append(button, icon);
      el.append(probe);
      const times = [el, ...el.querySelectorAll("*")].flatMap((node) => {
        const s = getComputedStyle(node);
        return [s.transitionDuration, s.animationDuration].flatMap((value) =>
          value.split(",").map((seconds) => parseFloat(seconds) * 1000),
        );
      });
      probe.remove();
      return [...new Set(times)];
    });
    console.log("알림(ms)", reducedMotion, durations);
    expect(Math.max(...durations)).toBeLessThanOrEqual(
      reducedMotion === "reduce" ? 0 : 200,
    );
  }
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
    await expect(page.getByText("지금 처리할 신고가 없어요")).toBeVisible();
  });
