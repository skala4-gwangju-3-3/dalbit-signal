import { test, expect } from "@playwright/test";
test("E18 콘솔 경고와 오류", async ({ page }) => {
  const errors: string[] = [];
  let warned = false;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.text().includes("멈추세요!")) warned = true;
    if (m.type() === "error") errors.push(m.text());
  });
  await page.goto("/r/h3Nc8sYd1QeK6uWa");
  await expect(page.getByRole("textbox")).toBeVisible();
  expect(warned).toBe(true);
  expect(errors).toEqual([]);
});
