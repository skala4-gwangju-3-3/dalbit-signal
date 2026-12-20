import { expect, test, type Page } from "@playwright/test";

async function openPreview(page: Page) {
  await page.clock.install({ time: new Date("2026-12-01T00:00:00Z") });
  await page.clock.pauseAt(new Date("2026-12-01T00:01:00Z"));
  await page.goto("/");
  await page.clock.runFor(100); // 첫 화면을 그린 뒤 그림을 미리 읽는 두 프레임
  const figure = page.locator(".shots[data-ready]");
  await expect(figure.locator(".device-toggle")).toBeEnabled();
  return figure;
}

for (const reducedMotion of ["reduce", "no-preference"] as const) {
  test(`홈 기기: 두 화면과 설명이 함께 자동 순환한다 (${reducedMotion})`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion });
    await page.setViewportSize({ width: 1280, height: 800 });
    const figure = await openPreview(page);
    const interval = reducedMotion === "reduce" ? 8000 : 5500;
    const current = figure.locator("button[aria-current=step]");
    const tablet = figure.locator(".tablet img:not([aria-hidden])");
    const phone = figure.locator(".phone img:not([aria-hidden])");
    const caption = figure.locator("figcaption span:not([aria-hidden])");
    const steps = [
      ["1단계: 민원 위험도", "forecast-small", "signal-small", "오후 3시"],
      ["2단계: QR 민원 접수", "ops-small", "report-med", "가상 민원"],
      ["3단계: 상생지원단 회신", "detail-small", "duty-med", "내 민원"],
    ];

    const bounds = await figure.boundingBox();
    for (const [label, wide, narrow, text] of steps) {
      await page.clock.fastForward(interval - 200);
      await expect(current).toHaveAccessibleName(label);
      // 그림 주소에는 파일 내용 해시(?v=)가 붙는다. 옛 그림이 캐시에 남지 않게 하려는 것이다.
      await expect(tablet).toHaveAttribute("src", new RegExp(`^/device/${wide}\\.webp\\?v=[0-9a-f]{8}$`));
      await expect(phone).toHaveAttribute("src", new RegExp(`^/device/${narrow}\\.webp\\?v=[0-9a-f]{8}$`));
      await expect(caption).toContainText(text);
      expect(await figure.boundingBox()).toEqual(bounds);
      await page.clock.fastForward(200);
    }
    await expect(current).toHaveAccessibleName(steps[0][0]);
    const fades = await figure.evaluate(async (el) => {
      const items = Array.from(el.querySelectorAll(".screen img, figcaption span"));
      await Promise.all(items.flatMap((item) => item.getAnimations().map((a) => a.finished)));
      el.querySelectorAll("button")[1].click();
      return items.flatMap((item) =>
        item.getAnimations().map(({ effect }) => {
          const { delay, duration } = effect!.getTiming();
          return [delay, duration];
        }),
      );
    });
    // 태블릿·폰·설명마다 들어오고 나가는 한 쌍. 동작 줄이기에서는 즉시 교체한다.
    expect(fades).toEqual(reducedMotion === "reduce" ? [] : Array(6).fill([0, 600]));
  });
}

test("홈 기기: 직접 고르면 그 단계부터 시간을 다시 센다", async ({ page }) => {
  const figure = await openPreview(page);
  const current = figure.locator("button[aria-current=step]");
  await page.clock.fastForward(4500);
  await figure.getByRole("button", { name: "3단계: 상생지원단 회신" }).click();
  await expect(current).toHaveText("상생지원단 회신");
  await page.clock.fastForward(5400);
  await expect(current).toHaveText("상생지원단 회신");
  await page.clock.fastForward(100);
  await expect(current).toHaveText("민원 위험도");
});

test("홈 기기: 마우스·키보드·일시정지가 모두 풀리면 남은 시간부터 이어 간다", async ({ page }) => {
  const figure = await openPreview(page);
  const current = figure.locator("button[aria-current=step]");
  await page.clock.fastForward(3000);
  await figure.locator(".devices").hover();
  await page.clock.fastForward(6000);
  await expect(current).toHaveText("민원 위험도");
  await page.locator('.actions a[href="/guest"]').focus();
  await page.keyboard.press("Tab");
  await expect(current).toBeFocused();
  await page.mouse.move(0, 0);
  await page.clock.fastForward(6000);
  await expect(current).toHaveText("민원 위험도");
  await figure.getByRole("button", { name: "미리보기 일시정지" }).click();
  await page.clock.fastForward(6000);
  await expect(current).toHaveText("민원 위험도");
  await figure.getByRole("button", { name: "미리보기 재생" }).click();
  await page.clock.fastForward(2600);
  await expect(current).toHaveText("QR 민원 접수");
});

test("홈 기기: 첫 단추와 미리보기가 첫 화면에 들어오고 도움말과 겹치지 않는다", async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [[1440, 900], [1280, 800], [1024, 768], [390, 844], [375, 812]]) {
    await page.setViewportSize({ width, height });
    for (const selector of ["h1", ".actions", ".devices", ".device-steps", "figcaption"]) {
      await expect(page.locator(selector)).toBeInViewport({ ratio: 1 });
    }
    const crowded = await page.evaluate(() => {
      const help = document.querySelector(".guide-fab")!.getBoundingClientRect();
      return Array.from(document.querySelectorAll(".device-steps button")).some((el) => {
        const r = el.getBoundingClientRect();
        const label = document.createRange();
        label.selectNodeContents(el);
        return label.getClientRects().length > 1 ||
          (r.right > help.left && r.bottom > help.top && r.top < help.bottom);
      });
    });
    expect(crowded).toBe(false);
  }
});
