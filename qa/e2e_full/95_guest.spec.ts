import { expect, type Page } from "@playwright/test";
import { asGuest, bar, checkScreen, guestPath, roles, test, type Role } from "./helpers_guest";

async function dashboardReady(page: Page) {
  // 신고와 지표보다 늦게 뜨는 지도 또는 대체 목록도 준비된 뒤에 캡처한다.
  await expect(page.locator(".metrics .ratios")).toBeVisible();
  await expect(page.locator(".zones .zone-hit, .area-summary button").first()).toBeVisible();
  await expect(page.locator(".queue .record, .queue .empty").first()).toBeVisible();
}

// 원격에서는 한 번 진입한 뒤 같은 페이지를 두 폭으로 확인한다. 로그아웃도 보내지 않는다.
test("@guest-smoke 운영 상황판 한 세션", async ({ page, auth }) => {
  await page.goto("/guest?role=ops");
  await expect(page).toHaveURL("/ops");
  await expect(bar(page)).toContainText("보기 전용");
  await dashboardReady(page);
  await checkScreen(page, "ops-entry");
  if (page.viewportSize()!.width === 1440) {
    await page.setViewportSize({ width: 390, height: 844 });
    await checkScreen(page, "ops-entry-mobile");
  }
  expect(auth).toEqual([guestPath]);
});

const menus = {
  merchant: ["/m", "/ops/signal"],
  duty: ["/m", "/ops", "/ops/signal", "/ops/duty"],
  ops: ["/ops", "/ops/signal", "/ops/duty", "/ops/system"],
  gu: ["/ops", "/ops/signal", "/ops/duty"],
};

async function detail(page: Page, role: Role, inbox: boolean) {
  const list = page.locator(inbox ? ".inbox" : ".queue");
  await list.locator(".record:visible").first().click();
  const panel = inbox ? page.locator(".details") : page.getByRole("dialog", { name: "민원 상세" });
  await expect(panel.locator(".report-heading")).toBeVisible();
  if (!inbox) await expect(panel.locator(".guest-bar")).toBeVisible();
  if (role !== "merchant") await expect(panel.locator(".classification")).toBeVisible();
  expect.soft(await panel.locator(".time-tools").count(), "시간 이동 도구").toBe(0);
  expect.soft(await panel.getByText(/시간 이동 \+|민원인 화면 열기/).count(), "시간 이동·민원인 화면").toBe(0);
  if (role === "gu") await expect(panel.locator(".handle, .review-actions")).toHaveCount(0);
  await expect(panel.locator(".handle button:enabled, .review-actions button:enabled")).toHaveCount(0);
  const writes = panel.locator("button").filter({
    hasText: /열람 확인|조치 완료|분류 고치기|개인정보 가리기|민원 숨기기|지자체 이관하기|초안 만들기|회신 승인|진행 안내 보내기/,
  });
  if (role === "gu") await expect(writes).toHaveCount(0);
  for (const button of await writes.all()) {
    await expect(button).toHaveJSProperty("disabled", true);
    await expect(button).toHaveAttribute("aria-disabled", "true");
  }
  const focusable = panel.locator('[readonly]:not([disabled]):not([tabindex="-1"])');
  expect.soft(await focusable.count(), "포커스 가능한 읽기 전용 입력칸").toBe(0);
  await checkScreen(page, `${role}-${inbox ? "inbox" : "ops"}-detail`);
  await panel.getByRole("button", { name: inbox ? "목록으로" : "닫기" }).click();
  await expect(panel.locator(".report-heading")).toHaveCount(0);
}

async function reports(page: Page, role: Role, inbox: boolean) {
  const label = `${role}-${inbox ? "inbox" : "ops"}`;
  const list = page.locator(inbox ? ".inbox" : ".queue");
  if (inbox) {
    await expect(page.locator("h1")).toHaveText(role === "merchant" ? "가게 · 민원 처리" : "처리반 · 민원 처리");
  } else {
    await dashboardReady(page);
    await expect(list.locator('.tabs [aria-pressed="true"]')).toContainText(role === "gu" ? "지자체 이관" : "처리할 것");
  }
  await page.locator(".notifications summary").click();
  await expect(page.locator(".notice-panel")).toBeVisible();
  await checkScreen(page, `${label}-alerts`);
  await expect(page.locator(".notifications button:enabled").filter({ hasText: "읽음 처리" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  if (role === "merchant") {
    await expect(list.getByText("오늘 할 일")).toBeVisible();
    const actions = list.locator(".prevention");
    if (await actions.isVisible())
      await expect(actions.getByText(/예정된 예방 조치가 없습니다|했어요/).first()).toBeVisible();
    const enabled = list.locator(".handle button:enabled, .prevention button:enabled");
    expect.soft(await enabled.filter({ hasText: /열람 확인|조치 완료|했어요/ }).count(), "활성 쓰기 버튼").toBe(0);
    await checkScreen(page, label);
    if (await list.locator(".history summary").isVisible()) {
      await list.locator(".history summary").click();
      await checkScreen(page, `${label}-history`);
    }
    await detail(page, role, inbox);
    return;
  }
  const names = inbox ? ["회신 대기", "처리할 것", "확인 필요", "끝남"] :
    role === "gu" ? ["지자체 이관", "처리할 것", "회신 완료", "전체"] : ["처리할 것", "지자체 이관", "회신 완료", "전체"];
  let opened = false;
  await expect(list.locator(".tabs button")).toHaveCount(names.length);
  // 비어 있는 큐는 건너뛰고 기존 신고 한 건만 연다. 신고를 만들지 않는다.
  for (const name of names) {
    const tab = list.locator(".tabs button").filter({ hasText: name });
    await tab.click();
    await expect(tab).toHaveAttribute("aria-pressed", "true");
    await expect(list.locator('[aria-busy="true"]')).toHaveCount(0);
    await expect(list.locator(".record, .empty").first()).toBeVisible();
    await checkScreen(page, `${label}-${name}`);
    if (!opened && await list.locator(".record").count()) {
      await detail(page, role, inbox);
      opened = true;
    }
  }
  expect.soft(opened, `${label} 상세를 열 민원 없음`).toBe(true);
}

async function signals(page: Page, role: Role, compare: boolean) {
  await expect(page.locator(".signal-page .tabs")).toBeVisible();
  const tabs = page.locator(".signal-page .tabs button");
  const labels = ["15시 예보", "지금"];
  if (compare) labels.push("예보 대 실제");
  await expect(tabs).toHaveText(labels);
  for (const tab of await tabs.all()) {
    const name = await tab.innerText();
    await tab.click();
    await expect(tab).toHaveAttribute("aria-pressed", "true");
    const ready = name === "예보 대 실제" ? ".compare" : ".matrix .cell, .signal-page .empty";
    await expect(page.locator(ready).first()).toBeVisible();
    await checkScreen(page, `${role}-signal-${name}`);
  }
}

for (const role of Object.keys(roles) as Role[]) {
  test(`${roles[role].name} · 새로고침과 모든 메뉴`, async ({ page, auth }) => {
    await asGuest(page, role, () => page.goto(`/guest?role=${role}`));
    const [me] = await Promise.all([page.waitForResponse("**/api/v1/me"), page.reload()]);
    const data = await me.json();
    expect([data.role, data.read_only]).toEqual([role, true]);
    await expect(bar(page)).toBeVisible();
    await expect(page.locator(".account .user")).toHaveText("둘러보기(보기 전용)");
    const nav = page.getByRole("navigation", { name: "직원 메뉴" });
    const links = await nav.locator("a").evaluateAll((links) => links.map((a) => a.getAttribute("href")));
    expect.soft(links.sort(), "권한별 메뉴").toEqual([...menus[role]].sort());
    for (const path of menus[role]) {
      await test.step(path, async () => {
        if (path !== roles[role].home) await nav.locator(`a[href="${path}"]`).click();
        await expect(page).toHaveURL(path);
        await expect(bar(page)).toContainText("보기 전용");
        const change = bar(page).getByText("역할 바꾸기", { exact: true });
        expect.soft(await change.isVisible(), `${path} 역할 바꾸기`).toBe(true);
        expect.soft(await page.getByText(roles[role].guide).first().isVisible(), `${path} 역할별 안내`).toBe(true);
        const hidden = page.locator("button:visible").filter({ hasText: /알림 켜기|시험 알림|시험 자료 초기화|이 기기를 팀 기기로/ });
        expect.soft(await hidden.count(), `${path} 직원 전용 버튼`).toBe(0);
        if (path === "/m" || path === "/ops") return reports(page, role, path === "/m");
        if (path === "/ops/signal") return signals(page, role, data.features.compare);
        if (path === "/ops/duty") {
          await expect(page.locator(".week-grid")).toBeVisible();
          expect.soft(await page.getByText(/알림 켜짐|알림 꺼짐/).count(), "근무표 알림 상태").toBe(0);
          await expect(page.locator(".week-grid button:enabled")).toHaveCount(0);
          if (role === "ops") await expect(page.getByRole("button", { name: /근무 추가/ }).first()).toBeDisabled();
        } else await expect(page.locator(".system-tables")).toBeVisible();
        await checkScreen(page, `${role}-${path.split("/").pop()}`);
      });
    }
    expect(auth).toEqual([guestPath]);
  });
}
