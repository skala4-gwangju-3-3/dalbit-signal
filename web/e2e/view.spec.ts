import { test, expect } from "@playwright/test";

test("상권, 구역, 이관 필터와 상세 복원 · 뒤로 가기로 닫기", async ({
  page,
}) => {
  await page.goto("/ops?status=all");
  const area = page.getByRole("combobox", { name: "상권" });
  await area.click();
  await page.getByRole("option", { name: "건대입구역" }).click();
  await expect(page.locator("article")).toHaveCount(1);
  await page.reload();
  await expect(area).toHaveText("건대입구역");
  await area.press("Home");
  await area.press("Enter");
  await page.locator(".zone").nth(1).click();
  const box = page.getByRole("button", { name: /^지자체 이관 [\d,]+$/ });
  await box.click();
  await page.locator("article .record").first().click();
  await expect(page.locator("dialog .timeline")).toBeVisible();
  await page.reload();
  await expect(page.locator("dialog .timeline")).toBeVisible();
  await page.goBack();
  await expect(page.locator("dialog")).toHaveCount(0);
  await expect(box).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".zone").nth(1)).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("신호 날짜 포커스, 탭·날짜·근거 복원과 가정 제출", async ({ page }) => {
  await page.goto("/ops/signal");
  await expect(page.locator(".basis h2")).toHaveAttribute(
    "title", "12월 18일(금) 21시",
  );
  await expect(page.locator(".basis p .light")).toHaveText("노랑 44.6점");
  await expect(page.locator(".basis tbody tr").first().locator("td").first()).toHaveText("인구");
  await expect(page.locator(".basis h2")).toHaveText("성수카페거리 1구역 · 21시", {
    useInnerText: true,
  });
  await page.getByRole("button", { name: "지금", exact: true }).click();
  await page.getByRole("combobox", { name: "상권" }).press("Tab");
  await expect(page.locator(".local-date")).toHaveCSS("outline-style", "solid");
  await page.getByLabel("날짜").fill("2026-12-16");
  await expect(page.getByLabel("날짜")).toHaveValue("2026-12-16");
  await expect(page.locator(".local-date span")).toHaveText("12월 16일(수)");
  await page.locator(".cell").last().click();
  await expect(page.locator(".cell").last()).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.reload();
  await expect(page.locator(".cell").last()).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(
    page.getByRole("button", { name: "지금", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("날짜")).toHaveValue("2026-12-16");
  await page.getByRole("button", { name: "가정 바꿔 보기" }).click();
  const sel = page.getByRole("combobox", { name: "혼잡" });
  await sel.click();
  await sel.press("Home");
  await sel.press("Space");
  const sent = page.waitForRequest(
    (req) => new URL(req.url()).searchParams.get("wi_congest") === "여유",
  );
  await page.getByRole("button", { name: "적용" }).click();
  await sent;
  await expect(page.locator(".hatch .basis")).toBeVisible();
});

test("상생지원단 탭 새로고침과 열람 후 다음 단추 포커스", async ({ page }) => {
  await page.goto("/m?mock=duty");
  await page.getByRole("button", { name: /끝남/ }).click();
  await expect(page).toHaveURL(/tab=done/);
  await page.reload();
  await expect(page.getByRole("button", { name: /끝남/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.goto("/m?mock=merchant");
  const alerts = page.locator(".notifications summary");
  await expect(alerts).toHaveCSS("height", "32px");
  await expect(alerts.locator("svg")).toBeVisible();
  const row = page.locator("article").first();
  await row.getByRole("button", { name: "열람 확인", exact: true }).press("Enter");
  await expect(
    row.getByRole("button", { name: "조치 완료", exact: true }),
  ).toBeFocused();
});

test("민원 목록 끝에서 페이드 해제 · 일반 목록과 가상 스크롤", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  for (const scenario of ["large", "many"]) {
    await page.goto("/ops?mock=" + scenario);
    const frame = page.locator(".report-window");
    const list = frame.locator(".report-scroll");
    await expect(list.locator("article").first()).toBeVisible();
    await expect(frame).toHaveAttribute("data-more", "");
    expect(
      await frame.evaluate((el) => getComputedStyle(el, "::after").height),
    ).toBe("16px");
    await list.evaluate((el) => (el.scrollTop = el.scrollHeight));
    await expect(frame).not.toHaveAttribute("data-more", "");
    await expect(list.locator("article").last()).toBeInViewport();
    await list.evaluate((el) => (el.scrollTop = 0));
    await expect(frame).toHaveAttribute("data-more", "");
    await page.getByRole("button", { name: /^지자체 이관 [\d,]+$/ }).click();
    await expect(frame.locator(".empty")).toBeVisible();
    await expect(frame).not.toHaveAttribute("data-more", "");
  }
});

test("이전 청크를 못 불러오면 세션에서 한 번만 복구", async ({ page }) => {
  let docs = 0;
  page.on("request", (req) => {
    if (req.resourceType() === "document") docs++;
  });
  await page.route("**/_next/static/chunks/obsolete.js", (route) =>
    route.fulfill({ status: 404 }),
  );
  await page.goto("/login");
  const fail = () =>
    page.evaluate(() => {
      const script = document.createElement("script");
      script.src = "/_next/static/chunks/obsolete.js";
      document.head.appendChild(script);
    });
  await fail();
  await expect.poll(() => docs).toBe(2);
  await page.waitForLoadState();
  await expect(
    page.getByRole("heading", { name: "직원 로그인" }),
  ).toBeVisible();
  await fail();
  await page.waitForTimeout(500);
  expect(docs).toBe(2);
});
