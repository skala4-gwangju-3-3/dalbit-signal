import { test, expect } from "@playwright/test";
import { assertClean, createReport, open, reportId, shot, staffApi } from "./helpers";
import { dialogChecks } from "./helpers_ui";
// 대화 상자·서랍 전수(X-06): role=dialog·이름, 포커스 갇힘, Esc, 배경 클릭, 다시 열기, 포커스 복귀. 실행 단추(확인·승인)는 누르지 않는다.
test.afterEach(() => assertClean());

test("[M-04][X-06] 가게 '조치 완료' 대화 상자: Esc·닫기·포커스 갇힘·복귀", async ({ browser }) => {
  const c = await createReport("대화 상자 점검 — 가게 앞 담배꽁초(50_dialogs 가게)");
  const m = await staffApi("merchant1");
  const id = await reportId(m, c.code);
  expect((await m.post(`/api/v1/reports/${id}/ack`)).status()).toBe(200);
  await m.dispose();
  const { page } = await open(browser, "merchant1");
  await page.goto("/m");
  const row = page.locator("article").filter({ hasText: c.code });
  await expect(row).toBeVisible({ timeout: 15000 });
  const opener = row.getByRole("button", { name: /^조치 완료$/ });
  await dialogChecks(page, opener, /어떻게 조치/);
  // 선택지 단추가 다 보이는지(누르지 않음)
  await opener.click();
  const dlg = page.getByRole("dialog");
  await expect(dlg.getByRole("button")).toHaveCount(5); // 닫기 + 선택지 4개
  await expect(dlg.getByLabel(/메모/)).toBeVisible();
  await shot(page, "50-가게-조치대화상자");
  await page.keyboard.press("Escape");
});

test("[D-06][D-09][D-10][D-11][D-12][X-06] 상생지원단 상세: 승인 확인·고치기·가리기·숨기기·지자체 이관하기 대화 상자", async ({ browser }) => {
  const c = await createReport("대화 상자 점검 — 골목 소음(50_dialogs 상생지원단)");
  const m = await staffApi("merchant1");
  const id = await reportId(m, c.code);
  expect((await m.post(`/api/v1/reports/${id}/ack`)).status()).toBe(200);
  await new Promise((s) => setTimeout(s, 1100));
  expect((await m.post(`/api/v1/reports/${id}/resolve`, { data: { code: "warned", memo: "" } })).status()).toBe(200);
  await m.dispose();
  const { page } = await open(browser, "duty");
  await page.goto("/m");
  await page.locator(".tabs").getByRole("button", { name: /회신 대기/ }).click();
  const row = page.locator("article").filter({ hasText: c.code });
  await expect(row).toBeVisible({ timeout: 15000 });
  await row.locator(".record").click();
  const details = page.locator(".details");
  await expect(details.getByRole("heading", { level: 2 })).toContainText(c.code);
  await details.getByLabel("회신 글").fill("확인하여 조치했습니다. 고맙습니다.");
  await dialogChecks(page, details.getByRole("button", { name: /^회신 승인$/ }), /이 글로 민원인에게 회신합니다/);
  await dialogChecks(page, details.getByRole("button", { name: /^진행 안내 보내기$/ }), /이 글로 민원인에게 회신합니다/);
  for (const name of ["분류 고치기", "개인정보 가리기", "민원 숨기기", "지자체 이관하기"])
    await dialogChecks(page, details.getByRole("button", { name: new RegExp(`^${name}$`) }), new RegExp(name));
  await shot(page, "50-상생지원단-상세");
});

test("[O-05][X-06] 운영 상세 서랍: role=dialog '민원 상세'·Esc·닫기·포커스 복귀", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops");
  const first = page.locator(".panel article .record").first();
  await expect(first).toBeVisible();
  await dialogChecks(page, first, /민원 상세/);
  await first.click();
  await expect(page.getByRole("dialog", { name: /민원 상세/ }).getByRole("heading", { level: 2 }).nth(1)).toBeVisible();
  await shot(page, "50-운영-서랍");
  await page.keyboard.press("Escape");
});

test("[O-10][O-12][X-06] 운영 '시연 초기화'·'이 기기를 팀 기기로' 확인 대화 상자: 열고 닫기만(확인 금지)", async ({ browser }) => {
  const { page } = await open(browser, "ops");
  await page.goto("/ops");
  await page.locator(".panel").first().waitFor();
  if (await page.locator(".more").count()) await page.locator(".more summary").click();
  const reset = page.getByRole("button", { name: /^시험 자료 초기화$/ });
  if (!(await reset.count())) {
    test.info().annotations.push({ type: "시연 초기화", description: "단추 없음(시연 꺼짐)" });
    return;
  }
  await dialogChecks(page, reset, /시험 자료 초기화/);
  await reset.click();
  const dlg = page.getByRole("dialog", { name: /시험 자료 초기화/ });
  await expect(dlg).toContainText(/처음 상태/);
  await expect(dlg.getByRole("button", { name: /^확인$/ })).toBeEnabled();
  await shot(page, "50-운영-시연초기화-확인창");
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  const device = page.getByRole("button", { name: /팀 기기/ });
  await dialogChecks(page, device, /팀 기기/);
  await device.click();
  const d2 = page.getByRole("dialog", { name: /팀 기기/ });
  await expect(d2.getByRole("button", { name: /^확인$/ }), "기기 이름이 비면 확인 잠김").toBeDisabled();
  await page.keyboard.press("Escape");
  // 시간 이동 단추는 있는지·켜져 있는지만 본다(누르지 않음)
  if (await page.locator(".record[data-demo]").count()) {
    await page.locator(".record[data-demo]").first().click();
    await page.locator(".time-tools summary").click();
  }
  const age = page.getByRole("button", { name: /^\+20시간$/ });
  test.info().annotations.push({ type: "+20시간 단추", description: `${await age.count()}개, 첫 단추 enabled=${(await age.count()) ? await age.first().isEnabled() : "-"}` });
});
