import { test, expect } from "@playwright/test";

const fab = (page: import("@playwright/test").Page) =>
  page.getByRole("button", { name: "둘러보기 안내" });

// 수화 전에 누른 클릭은 사라지므로, 창이 열릴 때까지 한 번씩 다시 누른다.
async function openGuide(page: import("@playwright/test").Page) {
  await expect(async () => {
    if ((await page.getByRole("dialog").count()) === 0) await fab(page).click();
    await expect(page.getByRole("dialog")).toBeVisible({ timeout: 1000 });
  }).toPass();
}

for (const path of ["/", "/signal", "/about/data"]) {
  test(`안내 버튼 ${path}: 저절로 열리지 않고, 누르면 열리고 Esc·닫기·바깥 클릭으로 닫힌다`, async ({
    page,
  }) => {
    await page.goto(path);
    await expect(fab(page)).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    const box = await fab(page).boundingBox();
    expect(box!.width).toBeGreaterThanOrEqual(44);
    await openGuide(page);
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(
      dialog.getByRole("link", { name: /사용법 영상 보기/ }),
    ).toHaveAttribute("href", path === "/" ? "#howto" : "/#howto");
    // Tab 순환: 링크 → 닫기 → 링크
    await expect(dialog.getByRole("link")).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(dialog.getByRole("button", { name: "닫기" })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(dialog.getByRole("link")).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(fab(page)).toBeFocused();
    await fab(page).click();
    await dialog.getByRole("button", { name: "닫기" }).click();
    await expect(fab(page)).toBeFocused();
    await fab(page).click();
    await page.mouse.click(5, 300);
    await expect(dialog).toHaveCount(0);
  });
}

test("첫 화면 주 버튼은 사용법 영상 보기(#howto)", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "사용법 영상 보기" }),
  ).toHaveAttribute("href", "#howto");
  const guest = page.getByRole("link", { name: "화면별로 둘러보기" });
  await expect(guest).toHaveAttribute("href", "/guest");
  await expect(guest).toHaveAccessibleDescription(/상생지원단·운영 화면을 골라 봐요.*보기 전용/);
  await expect(page.getByRole("link", { name: "직원용 로그인" })).toHaveAttribute("title", "운영진·개발자 전용");
});

test("둘러보기 역할 화면에는 있고, 직원 로그인 화면에는 없다", async ({
  page,
}) => {
  await page.goto("/guest?role=ops");
  await expect(fab(page)).toBeVisible();
  await openGuide(page);
  await expect(page.getByRole("dialog")).toContainText("보기 전용");
  await page.goto("/login");
  await expect(fab(page)).toHaveCount(0);
});

test("옛 /try 주소는 홈의 사용법 영상 칸으로 넘어간다", async ({ page }) => {
  for (const old of ["/try", "/try/anything"]) {
    await page.goto(old);
    await expect(page).toHaveURL(/\/#howto$/);
    await expect(page.locator("#howto h2")).toHaveText("사용법 영상");
  }
});

test("사용법 영상 칸: 16:9, 소리 끔, 자막 트랙, 넘침 없음", async ({ page }) => {
  for (const [width, height] of [[1440, 900], [390, 844], [360, 640]]) {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    const v = page.locator("#howto video");
    await expect(v).toHaveJSProperty("muted", true);
    await expect(v.locator('track[kind="captions"]')).toHaveAttribute("src", "/media/howto-resident.vtt");
    const r = (await v.boundingBox())!;
    expect(Math.abs(r.width / r.height - 16 / 9)).toBeLessThan(0.02);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});
