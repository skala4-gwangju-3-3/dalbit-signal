import { test, expect } from "@playwright/test";
import { assertClean, createReport, kstStamp, open, qrToken, QA_TAG, reportId, shot, staffApi, track } from "./helpers";
import { focusVisible, RECEIPT, tabTo } from "./helpers_ui";
// 키보드만(Tab/Shift+Tab/Enter/Space/Escape) — 마우스 클릭 없음. 줄이 많은 목록은 locator.focus()로 그 줄에 포커스만 옮긴다(클릭 아님).
test.afterEach(() => assertClean());

test("[R-04][R-10][X-06] 키보드: 주민 QR → 글 → 보내기 → 접수증 → 내 민원", async ({ browser }) => {
  const { page } = await open(browser, null);
  await page.goto("/r/" + qrToken());
  await expect(page.getByRole("button", { name: /보내기/ })).toBeVisible();
  expect(await tabTo(page, (e) => e.tag === "TEXTAREA"), "Tab 으로 민원 칸 도달").toBe(true);
  await focusVisible(page, "민원 칸");
  await page.keyboard.type(`${QA_TAG} 키보드 점검 ${kstStamp()} 골목에 쓰레기가 쌓였어요`);
  expect(await tabTo(page, (e) => /보내기/.test(e.text), 5), "Tab 으로 보내기 도달").toBe(true);
  await focusVisible(page, "보내기");
  await page.keyboard.press("Enter");
  const h = page.locator(".receipt-code").filter({ hasText: RECEIPT });
  await expect(h).toBeVisible({ timeout: 5000 });
  const code = (await h.innerText()).trim();
  track(code);
  await expect(h, "접수증 번호로 포커스 이동").toBeFocused();
  await shot(page, "60-키보드-접수증");
  expect(await tabTo(page, (e) => /내 민원/.test(e.text), 6), "Tab 으로 '내 민원 보기'").toBe(true);
  await focusVisible(page, "내 민원 보기");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/s\//);
  await expect(page.locator("body")).toContainText(code);
});

test("[M-03][M-04][D-04][D-06][X-06] 키보드: 가게 열람 → 조치 완료 선택, 상생지원단 초안 → 승인 → 확인", async ({ browser }) => {
  const c = await createReport("키보드 점검 — 가게 앞 소음(60_keyboard)");
  // 가게
  const { page } = await open(browser, "merchant1");
  await page.goto("/m");
  const row = page.locator("article").filter({ hasText: c.code });
  await expect(row).toBeVisible({ timeout: 15000 });
  const ack = row.getByRole("button", { name: /^열람 확인$/ });
  await ack.focus();
  await focusVisible(page, "열람 확인");
  await page.keyboard.press("Enter");
  const done = row.getByRole("button", { name: /^조치 완료$/ });
  await expect(done).toBeVisible();
  // 열람 단추가 사라지면 포커스가 body 로 떨어진다 → 키보드 사용자는 처음부터 다시 Tab 해야 한다(기록만)
  const lost = await page.evaluate(() => document.activeElement === document.body);
  test.info().annotations.push({ type: "열람 뒤 포커스", description: lost ? "body 로 떨어짐" : "유지" });
  await done.focus();
  await page.keyboard.press("Space");
  const dlg = page.getByRole("dialog", { name: /어떻게 조치/ });
  await expect(dlg).toBeVisible();
  expect(await tabTo(page, (e) => /정리/.test(e.text), 8), "Tab 으로 '정리함'").toBe(true);
  await focusVisible(page, "정리함");
  await page.keyboard.press("Enter");
  await expect(dlg).toHaveCount(0);
  await expect(row.getByRole("button", { name: /^조치 완료$/ })).toHaveCount(0);
  await shot(page, "60-키보드-가게조치");

  // 당번
  const duty = (await open(browser, "duty")).page;
  await duty.goto("/m");
  const tab = duty.locator(".tabs").getByRole("button", { name: /회신 대기/ });
  await tab.focus();
  await focusVisible(duty, "탭");
  await duty.keyboard.press("Enter");
  await expect(tab).toHaveAttribute("aria-pressed", "true");
  const drow = duty.locator("article").filter({ hasText: c.code });
  await expect(drow).toBeVisible({ timeout: 15000 });
  await drow.locator(".record").focus();
  await focusVisible(duty, "민원 줄");
  await duty.keyboard.press("Enter");
  const details = duty.locator(".details");
  await expect(details.getByRole("heading", { level: 2 })).toContainText(c.code);
  const draft = details.getByRole("button", { name: /초안 만들기/ });
  await draft.focus();
  await focusVisible(duty, "초안 만들기");
  const t0 = Date.now();
  await duty.keyboard.press("Enter");
  const box = details.getByLabel("회신 글");
  await expect(box).not.toHaveValue("", { timeout: 10000 });
  test.info().annotations.push({ type: "초안 ms(키보드)", description: String(Date.now() - t0) });
  await box.focus();
  await duty.keyboard.press("End");
  await duty.keyboard.type(" (QA 키보드)");
  expect(await tabTo(duty, (e) => e.text === "회신 승인", 6), "Tab 으로 회신 승인").toBe(true);
  await focusVisible(duty, "회신 승인");
  await duty.keyboard.press("Enter");
  const confirm = duty.getByRole("dialog", { name: /민원인에게/ });
  await expect(confirm).toBeVisible();
  expect(await tabTo(duty, (e) => e.text === "회신 승인", 4), "대화 상자 안 회신 승인").toBe(true);
  await focusVisible(duty, "확인 회신 승인");
  await duty.keyboard.press("Enter");
  await expect(confirm).toHaveCount(0);
  await expect(details.locator(".reply").or(details.getByText("(QA 키보드)")).first()).toContainText("(QA 키보드)");
  await shot(duty, "60-키보드-상생지원단승인");
  // 신고자 화면에 회신
  const pub = (await open(browser, null)).page;
  await pub.goto(c.statusPath);
  await expect(pub.locator(".reply")).toContainText("(QA 키보드)", { timeout: 10000 });
});

test("[X-06] 키보드: 로그인·메인·/ops 의 모든 Tab 정지점에 보이는 포커스 표시", async ({ browser }) => {
  for (const [role, path, n] of [[null, "/", 8], [null, "/login", 6], ["ops", "/ops", 20], ["ops", "/ops/signal", 12]] as const) {
    const { page } = await open(browser, role);
    await page.goto(path);
    await expect(page.locator("main")).toBeVisible();
    await page.waitForLoadState("networkidle").catch(() => {});
    const bad: string[] = [];
    for (let i = 0; i < n; i++) {
      await page.keyboard.press("Tab");
      const s = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return null;
        const st = getComputedStyle(el);
        const ok = (st.outlineStyle !== "none" && parseFloat(st.outlineWidth) > 0) || (st.boxShadow && st.boxShadow !== "none");
        return ok ? null : `${el.tagName} "${(el.innerText || el.getAttribute("aria-label") || "").slice(0, 20)}"`;
      });
      if (s) bad.push(s);
    }
    expect.soft(bad, `${path} 포커스 표시 없는 정지점`).toEqual([]);
    await page.context().close();
  }
});
