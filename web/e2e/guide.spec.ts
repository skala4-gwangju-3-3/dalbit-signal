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
      dialog.getByRole("link", { name: /3분 체험 시작/ }),
    ).toHaveAttribute("href", "/try");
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

test("첫 화면 주 버튼은 3분 체험 시작(/try)", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "3분 체험 시작" }),
  ).toHaveAttribute("href", "/try");
  const guest = page.getByRole("link", { name: "화면별로 둘러보기" });
  await expect(guest).toHaveAttribute("href", "/guest");
  await expect(guest).toHaveAccessibleDescription(/가게·처리반·운영\(지자체 이관 포함\).*보기 전용/);
  await expect(page.getByRole("link", { name: "직원용 로그인" })).toHaveAttribute("title", "운영진·개발자 전용");
});

test("둘러보기 역할 화면에는 있고, /try·직원 로그인 화면에는 없다", async ({
  page,
}) => {
  await page.goto("/guest?role=ops");
  await expect(fab(page)).toBeVisible();
  await openGuide(page);
  await expect(page.getByRole("dialog")).toContainText("보기 전용");
  await page.goto("/try");
  await expect(fab(page)).toHaveCount(0);
  await page.goto("/login");
  await expect(fab(page)).toHaveCount(0);
});
