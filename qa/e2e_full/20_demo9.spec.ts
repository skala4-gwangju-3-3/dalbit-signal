import { test, expect, type Browser } from "@playwright/test";
import { assertClean, open, shot, noHorizontalOverflow, staffApi, kstStamp } from "./helpers";
import { psql } from "./paths";
import { btn, row, note, qrArea, selectArea, submitViaUi, merchantFor } from "./helpers_flow";
// 시연 9단계를 순서대로. 주민·운영·가게·당번은 각자 문맥.
// 1~8단계 시험은 태그 없이 돈다(+20/+24/되돌리기/초기화 안 건드림). 9단계까지는 @reset — 마지막에 따로 돌린다.
test.afterEach(() => assertClean());

async function demo(browser: Browser, step9: boolean) {
  const ops = await staffApi("ops");
  const area = await qrArea(ops);
  // 운영 화면을 먼저 띄워 둔다(새 신고가 맨 위에 뜨는 시간을 잰다)
  const { page: op } = await open(browser, "ops", "운영");
  await op.goto("/ops?status=all");
  await selectArea(op, area);
  await expect(op.locator("article").first()).toBeVisible({ timeout: 20000 });

  // 1. QR → 신고 → 접수증
  const { page: me } = await open(browser, null, "주민");
  const { code, ms } = await submitViaUi(me, "시연 흐름 시험: 가게 앞 쓰레기 봉투가 쌓여 냄새가 나요.");
  const tReceipt = Date.now();
  note("1 접수증 ms", ms);
  note("민원 번호", code);
  expect.soft(ms, "접수증 3초 안").toBeLessThan(3000);
  await shot(me, "flow-demo-1-접수증");

  // 2. /ops 새 신고가 맨 위(RT-01) · 규칙 → AI 분류(RT-02)
  const r = row(op, code);
  await expect(r).toBeVisible({ timeout: 20000 });
  const rt1 = Date.now() - tReceipt;
  note("RT-01 접수→/ops 보이기 ms", rt1);
  expect.soft(rt1, "RT-01 10초 안").toBeLessThan(10000);
  await r.locator(".record").click();
  const classification = op.locator("dialog.drawer .report-heading .classification").first();
  const firstLabel = (await classification.innerText()).match(/AI 분류|규칙으로 분류/)?.[0] ?? "?";
  note("2 처음 표시 분류", firstLabel);
  await expect(classification).toContainText("AI 분류", { timeout: 20000 });
  const rt2 = Date.now() - tReceipt;
  note("RT-02 접수→/ops 'AI 분류' 표시 ms", rt2);
  expect.soft(rt2, "RT-02 최대 10초").toBeLessThan(10000);
  // 맨 위: 기다리지 않고 지금 순간의 첫 줄을 본다(다른 작업자가 더 새 신고를 만들었으면 그 번호를 남긴다)
  const top = await op.locator("article").first().innerText();
  if (!top.includes(code)) {
    // 첫 줄이 다른 신고면 그 신고가 내 것보다 늦게 접수됐어야 한다(최신순)
    const topCode = top.match(/[A-Z0-9]{2,4}-[A-Z0-9]{4}/)?.[0] ?? "?";
    note("2 첫 줄이 다른 민원", topCode);
    const items = (await (await ops.get("/api/v1/reports?limit=200")).json()).items as { public_code: string; created_at: string }[];
    const at = (c: string) => Date.parse(items.find((x) => x.public_code === c)?.created_at ?? "0");
    expect.soft(at(topCode), `맨 위 ${topCode} 가 ${code} 보다 새 민원`).toBeGreaterThanOrEqual(at(code));
  }
  await shot(op, "flow-demo-2-운영-AI분류");
  await op.locator("dialog.drawer").getByRole("button", { name: "닫기" }).click();

  // 3. 가게 열람 → 조치 완료
  const { page: shop } = await open(browser, await merchantFor(code), "가게");
  await shop.goto("/m");
  const sr = row(shop, code);
  await expect(sr).toBeVisible({ timeout: 15000 });
  await sr.getByRole("button", { name: /^\s*열람 확인\s*$/ }).click();
  await sr.getByRole("button", { name: /^\s*조치 완료\s*$/ }).click();
  const dlg = shop.getByRole("dialog", { name: /어떻게 조치했나요/ });
  await dlg.getByRole("button", { name: /정리함/ }).click();
  await expect(dlg).toHaveCount(0);
  await expect(sr).toContainText("조치 완료");
  await shot(shop, "flow-demo-3-가게");

  // 4. 당번 초안 → 한 낱말 고쳐 승인
  const { page: duty } = await open(browser, "duty", "처리반");
  await duty.goto("/m");
  await btn(duty, /^회신 대기 \d+/).click();
  const dr = row(duty, code);
  await expect(dr).toBeVisible({ timeout: 15000 });
  await dr.getByRole("button", { name: new RegExp(code) }).click();
  const t4 = Date.now();
  await btn(duty, /^초안 만들기$/).click();
  const box = duty.getByLabel("회신 글");
  await expect(box).not.toHaveValue("", { timeout: 15000 });
  const draftMs = Date.now() - t4;
  note("4 초안 ms", draftMs);
  const word = `QA${kstStamp().replace(/:/g, "")}`;
  const draft = await box.inputValue();
  const edited = draft.replace(/\S+/, word); // 첫 낱말 하나만 바꾼다
  await box.fill(edited);
  await btn(duty, /^회신 승인$/).click();
  const confirm = duty.getByRole("dialog", { name: /민원인에게 이 글이 나갑니다/ });
  await confirm.getByRole("button", { name: /^\s*회신 승인\s*$/ }).click();
  const t5 = Date.now();
  await expect(confirm).toHaveCount(0);
  await shot(duty, "flow-demo-4-처리반승인");

  // 5. 주민 내 신고 회신 도착(RT-03)
  await me.getByRole("link", { name: /내 민원 보기/ }).click();
  await expect(me.getByText(word)).toBeVisible({ timeout: 15000 });
  const rt3 = Date.now() - t5;
  note("RT-03 승인→주민 회신 ms(화면 이동 포함)", rt3);
  expect.soft(rt3, "RT-03 5초 안").toBeLessThan(5000);
  await expect(me.locator("[data-done=true]")).toHaveCount(4);
  await noHorizontalOverflow(me);
  await shot(me, "flow-demo-5-주민회신");

  // 6. /ops/signal 오늘 밤 신호와 근거
  await op.goto("/ops/signal");
  const cell = op.getByRole("button", { name: /\d+시.*\d+(\.\d)?점/ }).first();
  await expect(cell.or(op.getByText(/15시 예보는/))).toBeVisible({ timeout: 20000 });
  if (!(await cell.isVisible())) await btn(op, "지금").click();
  await cell.click();
  await expect(op.getByRole("table").first()).toBeVisible();
  await expect(op.locator(".basis tbody tr").filter({ hasText: "날씨 보정" }).getByText(/^×\d+(?:\.\d+)?$/)).toBeVisible();
  await shot(op, "flow-demo-6-신호");

  // 7. /ops 최근 7일 리포트
  await op.goto("/ops?status=all");
  const t7 = Date.now();
  await btn(op, "최근 7일 리포트").click();
  const rep = op.getByRole("dialog", { name: "최근 7일 리포트" });
  await expect(rep.getByRole("table")).toBeVisible();
  note("7 리포트 대화상자 ms", Date.now() - t7);
  const narrative = await rep.getByRole("heading", { name: /^요약$/ }).count();
  note("7 자동 요약 문장", narrative ? "있음" : "없음");
  await shot(op, "flow-demo-7-리포트");
  await rep.getByRole("button", { name: /^\s*닫기\s*$/ }).click();

  // 8. /try 셀프 체험(주민→가게→당번→회신) — 실행당 /try 2번(폭 2개)
  const { page: t } = await open(browser, null, "체험");
  await t.goto("/try");
  await expect(t.getByRole("heading", { name: /민원인 역할/ })).toBeVisible({ timeout: 15000 });
  const tmark = `체험${Date.now().toString(36).slice(-6)}`;
  await t.getByRole("textbox").first().fill(`[QA시험] ${tmark} 가게 앞 음악 소리가 너무 커요`);
  const t8 = Date.now();
  await btn(t, "보내기").click();
  await expect(t.getByRole("heading", { name: /가게 역할/ })).toBeVisible({ timeout: 10000 });
  await btn(t, "열람 확인").click();
  await btn(t, "조치 완료").click();
  await expect(t.getByRole("heading", { name: /처리반 역할/ })).toBeVisible({ timeout: 10000 });
  await btn(t, "초안 만들기").click();
  await expect(btn(t, "회신 승인")).toBeVisible({ timeout: 15000 });
  const sdraft = await t.getByRole("textbox").first().inputValue();
  await btn(t, "회신 승인").click();
  await expect(t.getByRole("heading", { name: /민원인 역할/ })).toBeVisible({ timeout: 10000 });
  await expect(t.locator("main")).toContainText(sdraft.slice(0, 10));
  note("8 체험 한 바퀴 ms", Date.now() - t8);
  // DATA-06: 체험 신고는 본 상황판(운영 목록·알림)에 안 섞인다
  const opsList = await (await ops.get("/api/v1/reports?limit=200")).text();
  expect.soft(opsList.includes(tmark), "운영 목록에 체험 민원 없음(DATA-06)").toBe(false);
  const dbHit = psql(`select count(*) from app.reports where not is_sandbox and text_masked like '%${tmark}%'`);
  expect.soft(dbHit, "체험 글이 본 민원(is_sandbox=false)로 저장되지 않음").toBe("0");
  expect.soft(psql(`select count(*) from app.reports where is_sandbox and text_masked like '%${tmark}%'`), "체험 민원은 is_sandbox 로 1건 저장(대조군)").toBe("1");
  await noHorizontalOverflow(t);
  await shot(t, "flow-demo-8-체험");

  if (step9) {
    // 9. 시연 신고 +20시간 → +24시간(자치구 인계) → 되돌리기 → 시연 초기화 (@reset 전용)
    const item = op.locator("article").filter({ has: op.locator(".record[data-demo]") }).first();
    await expect(item).toBeVisible();
    const demoCode = (await item.getByRole("button").first().innerText()).match(/[A-Z0-9]{2,4}-[A-Z0-9]{4}/)![0];
    const record = row(op, demoCode);
    await record.locator(".record").click();
    const mine = op.locator("dialog.drawer").filter({ hasText: demoCode });
    await mine.locator(".time-tools summary").click();
    await mine.getByRole("button", { name: /^\s*\+20시간\s*$/ }).click();
    await expect(mine).toContainText("시간 이동 +20시간", { timeout: 30000 });
    await mine.getByRole("button", { name: /^\s*\+24시간\s*$/ }).click();
    await mine.locator(".shift").filter({ hasText: "+24시간" }).waitFor();
    await mine.getByRole("button", { name: "닫기" }).click();
    await op.getByRole("button", { name: /^지자체 이관 [\d,]+$/ }).click();
    await record.locator(".record").click();
    await mine.locator(".time-tools summary").click();
    await expect(mine).toContainText("지자체 이관", { timeout: 30000 });
    await shot(op, "flow-demo-9-이관");
    await mine.getByRole("button", { name: /^\s*되돌리기\s*$/ }).click();
    // 인계 뒤엔 "지자체에 넘김" 배지도 같은 .shift라 가상 민원 배지만 집는다
    await expect(mine.locator(".shift").filter({ hasText: "가상" })).not.toContainText("시간 이동", { timeout: 30000 });
    await mine.getByRole("button", { name: "닫기" }).click();
    await op.getByRole("button", { name: /^처리할 것 [\d,]+$/ }).click();
    await op.locator(".more summary").click();
    const t9 = Date.now();
    await btn(op, "시험 자료 초기화").click();
    const c = op.getByRole("dialog", { name: "시험 자료 초기화" });
    await c.getByRole("button", { name: /^\s*확인\s*$/ }).click();
    await expect(op.getByRole("status").filter({ hasText: /초기화 완료 \(\d{1,3}(?:,\d{3})*ms\)/ })).toBeVisible({ timeout: 30000 });
    note("9 초기화 ms", Date.now() - t9);
  }
  await ops.dispose();
}

test("[DEMO-01][DEMO-02][DEMO-03][DEMO-04][DEMO-05][DEMO-06][DEMO-07][DEMO-08][RT-01][RT-02][RT-03][DATA-06] 시연 1~8단계", async ({ browser }) => {
  test.setTimeout(240000);
  await demo(browser, false);
});

test("[DEMO-01][DEMO-02][DEMO-03][DEMO-04][DEMO-05][DEMO-06][DEMO-07][DEMO-08][DEMO-09][O-10][O-11][RT-04] 시연 9단계 전체 @reset", async ({ browser }) => {
  test.setTimeout(300000);
  await demo(browser, true);
});
