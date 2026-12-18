import { expect, test, type Locator } from "@playwright/test";

async function locked(button: Locator) {
  await expect(button).toBeVisible();
  await expect(button).toHaveJSProperty("disabled", true);
  await expect(button).toHaveAttribute("aria-disabled", "true");
  await expect(button).toHaveAttribute("title", "보기 전용");
}

// Both projects (m390, d1440) start with an empty cookie jar. Never seed a report.
test("첫 화면에서 보기 전용 운영 상황판을 둘러보고 나간다", async ({
  page,
}) => {
  const writes: string[] = [],
    errors: string[] = [],
    auth: string[] = [];
  await page.route("**/*", async (route) => {
    const req = route.request();
    if (/^(POST|PUT|PATCH|DELETE)$/.test(req.method())) {
      const path = new URL(req.url()).pathname;
      if (
        req.method() === "POST" &&
        /^\/api\/v1\/auth\/(guest|logout)$/.test(path)
      ) {
        auth.push(path);
      } else {
        writes.push(`${req.method()} ${path}`);
        return route.abort();
      }
    }
    await route.continue();
  });
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(msg.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (r) => {
    if (r.status() >= 400)
      errors.push(`${r.status()} ${new URL(r.url()).pathname}`);
  });
  await page.goto("/");
  await page.getByRole("link", { name: /운영 상황판 둘러보기/ }).click();
  await expect(page).toHaveURL(/\/ops$/);
  const bar = page.getByRole("complementary", { name: "둘러보기" });
  await expect(bar).toBeVisible();
  await expect(bar).toContainText(
    "둘러보기 중 · 보기 전용입니다. 처리·회신은 직원 로그인 뒤 할 수 있어요.",
  );
  await expect(page.locator(".account .user")).toHaveText(
    "둘러보기(보기 전용)",
  );
  for (const name of ["알림 켜기", "시험 알림"])
    await locked(page.getByRole("button", { name }));
  const records = page.locator(".queue .record");
  await expect(records.first()).toBeVisible();
  expect(await records.count()).toBeGreaterThan(0);
  await expect(page.locator(".metrics .ratios")).toBeVisible();
  const more = page.locator(".tools .more summary");
  if (await more.isVisible()) {
    await more.click();
    await locked(page.getByRole("button", { name: "시험 자료 초기화" }));
    await locked(page.getByRole("button", { name: "이 기기를 팀 기기로" }));
    await more.click();
  }
  await page.locator(".notifications summary").click();
  const read = page.getByRole("button", { name: "읽음 처리" }).first();
  if (await read.isVisible()) await locked(read);
  await page.keyboard.press("Escape");
  await records.first().click();
  const drawer = page.getByRole("dialog", { name: "신고 상세" });
  await expect(drawer.locator(".classification")).toBeVisible();
  await expect(drawer.locator(".guest-bar")).toBeVisible();
  for (const name of [
    "분류 고치기",
    "개인정보 가리기",
    "신고 숨기기",
    "자치구로 넘기기",
    "초안 만들기",
    "회신 승인",
  ])
    await locked(drawer.getByRole("button", { name, exact: true }));
  await expect(drawer.locator(".handle button:enabled")).toHaveCount(0);
  const age = drawer.locator(".time-tools summary");
  if (await age.isVisible()) {
    await age.click();
    for (const button of await drawer.locator(".age button").all())
      await locked(button);
  }
  await drawer.getByRole("button", { name: "닫기" }).click();
  await expect(drawer).toHaveCount(0);

  for (const [path, ready] of [
    ["signal", ".matrix .cell"],
    ["system", ".system-tables"],
    ["duty", ".week-grid"],
  ]) {
    await page.locator(`nav a[href="/ops/${path}"]`).click();
    await expect(page).toHaveURL(new RegExp(`/ops/${path}$`));
    await expect(bar).toBeVisible();
    await expect(page.locator(ready).first()).toBeVisible();
    await expect(page.locator(".problem")).toHaveCount(0);
  }
  await locked(page.getByRole("button", { name: "근무 추가", exact: true }));
  await page.getByRole("link", { name: "QR 인쇄" }).click();
  await expect(
    page.getByText("QR 인쇄는 직원 계정에서만 할 수 있어요."),
  ).toBeVisible();
  await expect(page.locator("canvas")).toHaveCount(0);
  await bar.getByRole("button", { name: "나가기" }).click();
  await expect(page).toHaveURL("/");
  await page.goto("/ops");
  await expect(page).toHaveURL(/\/login(?:\?|$)/);
  await expect(
    page.getByRole("heading", { name: "직원 로그인" }),
  ).toBeVisible();
  expect(auth).toEqual(["/api/v1/auth/guest", "/api/v1/auth/logout"]);
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});
