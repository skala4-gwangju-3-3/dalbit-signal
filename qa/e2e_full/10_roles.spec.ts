import { test, expect, request as pwRequest } from "@playwright/test";
import { assertClean, open, shot, noHorizontalOverflow, createReport, staffApi, reportId, qrToken, kstStamp } from "./helpers";
import { btn, row, note, qrArea, selectArea, submitViaUi, merchantFor, kstDay, fitsViewport, num, fmt } from "./helpers_flow";
// 역할별 종단(운영 주소). 자기 QA 신고([QA시험])에만 열람·조치·회신·숨김을 한다.
// 시연 초기화·+20/+24시간·되돌리기(시연)는 누르지 않는다. 셀프 체험(/try)은 여기서 쓰지 않는다.
test.afterEach(() => assertClean());

test("[R-01][O-01] 사당역 QR 민원이 운영 목록에 보인다", async ({ browser }) => {
  const { page: ops } = await open(browser, "ops");
  const response = await ops.request.get("/api/v1/areas");
  expect(response.status()).toBe(200);
  const { areas } = await response.json();
  const area = areas.find((a: { id: string }) => a.id === "sadang");
  const zone = area.zones.find((z: { id: string }) => z.id === "SD-1");
  expect(Boolean(zone.qr_token)).toBe(true);
  const { page } = await open(browser, null);
  const { code } = await submitViaUi(page, "사당역 앞에 쓰레기가 쌓여 있습니다.", zone.qr_token);
  expect(code).toMatch(/^SD1-/);
  await page.goto("/");
  await ops.goto("/ops?status=all");
  await selectArea(ops, area.id);
  await expect(row(ops, code)).toContainText(zone.name);
  await noHorizontalOverflow(ops);
});

test("[R-01][R-04][R-10][R-12][R-13][M-02][M-03][M-04][M-05][M-07][D-01][D-02][D-04][D-05][D-06] 주민→가게(열람·되돌리기·조치)→상생지원단(초안·고침·승인)→주민 회신·만족도", async ({ browser }) => {
  const cfg = await (await (await pwRequest.newContext({ baseURL: test.info().project.use.baseURL })).get("/api/v1/public/config")).json();
  // 주민: QR 화면
  const { page: me } = await open(browser, null, "주민");
  await me.goto("/r/" + qrToken());
  await expect(me.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(me.locator('a[href="tel:112"]')).toBeVisible();
  await expect(me.locator('a[href="tel:119"]')).toBeVisible();
  await expect(me.locator('input[type="file"]'), "사진 첨부 꺼짐(features.photo=false) → 파일 칸 없음").toHaveCount(cfg.features?.photo ? 1 : 0);
  await noHorizontalOverflow(me);
  await shot(me, "flow-roles-01-QR화면");
  const { code, ms, text } = await submitViaUi(me, "가게 앞 골목에 쓰레기 봉투가 쌓여서 냄새가 나요. 역할 종단 시험.");
  note("접수증 ms", ms);
  note("민원 번호", code);
  expect(ms, "접수증 3초 안(R-04)").toBeLessThan(3000);
  await shot(me, "flow-roles-02-접수증");
  await me.getByRole("link", { name: /내 민원 보기/ }).click();
  await expect(me.locator("main .unit").filter({ hasText: code })).toBeVisible();
  await expect(me.locator("[data-done]"), "4단계(R-10)").toHaveCount(4);
  await expect(me.locator("body"), "내 글은 안 보임").not.toContainText(text.slice(-20));
  await noHorizontalOverflow(me);

  // 가게: 목록 → 열람 → 되돌리기(10초 안) → 다시 열람 → 조치 완료(메모 + 고르기)
  const shopRole = await merchantFor(code);
  const { page: shop } = await open(browser, shopRole, "가게");
  await shop.goto("/m");
  const r = row(shop, code);
  await expect(r).toBeVisible({ timeout: 15000 });
  // M-07 가게에게 없는 것: 승인·숨기기·고치기·가리기 단추 없음
  await r.getByRole("button", { name: new RegExp(code) }).click();
  await expect(shop.getByRole("heading", { name: new RegExp(code) })).toBeVisible();
  await expect(shop.getByRole("button", { name: /^(회신 승인|민원 숨기기|분류 고치기|개인정보 가리기|초안 만들기)$/ })).toHaveCount(0);
  await expect(shop.getByText(/확신도/)).toHaveCount(0);
  // M-10: 휴대폰은 상세만 보이므로 '목록으로'로 돌아간다
  await btn(shop, "목록으로").click();
  await r.getByRole("button", { name: /^\s*열람 확인\s*$/ }).click();
  const undo = r.getByRole("button", { name: /^\s*되돌리기\s*$/ });
  const done = r.getByRole("button", { name: /^\s*조치 완료\s*$/ });
  await expect(done).toBeVisible();
  const tUndo = Date.now();
  await expect(undo, "열람 직후 되돌리기(M-05)").toBeVisible();
  await undo.click();
  await expect(r.getByRole("button", { name: /^\s*열람 확인\s*$/ }), "되돌리면 다시 열람 확인").toBeVisible();
  note("열람→되돌리기 완료 ms", Date.now() - tUndo);
  await r.getByRole("button", { name: /^\s*열람 확인\s*$/ }).click();
  await expect(done).toBeVisible();
  await done.click();
  const dlg = shop.getByRole("dialog", { name: /어떻게 조치했나요/ });
  await expect(dlg).toBeVisible();
  await expect(dlg.locator('input[type="file"]'), "조치 사진 칸 없음(photo 꺼짐)").toHaveCount(0);
  const memo = dlg.getByLabel(/메모/);
  if (await memo.count()) await memo.fill(`${kstStamp()} QA 메모`);
  await expect(dlg.getByRole("button")).toHaveCount(5); // 닫기 + 4가지 조치
  await noHorizontalOverflow(shop);
  await shot(shop, "flow-roles-03-가게-조치대화상자");
  await dlg.getByRole("button", { name: /정리함/ }).click();
  await expect(dlg).toHaveCount(0);
  await expect(r).toContainText(/조치 완료/);
  // 조치 직후 되돌리기 단추가 뜨는지만 보고 누르지 않는다. 10초 뒤 사라지는지(M-05)
  await expect(undo).toBeVisible();
  await expect(undo, "10초 지나면 되돌리기 사라짐").toHaveCount(0, { timeout: 15000 });
  await shot(shop, "flow-roles-04-가게-조치완료");
  // M-07: 남의 가게 신고는 403(배정 안 된 다른 가게 계정으로 상세 API)
  const other = shopRole === "merchant1" ? "merchant2" : "merchant1";
  const opsApi = await staffApi("ops");
  const rid = await reportId(opsApi, code);
  const oApi = await staffApi(other);
  const mine2 = (await (await oApi.get("/api/v1/reports?limit=200")).json()).items.some((x: { public_code: string }) => x.public_code === code);
  if (!mine2) expect.soft((await oApi.get(`/api/v1/reports/${rid}`)).status(), "남의 가게 민원 상세 403").toBe(403);
  else {
    // 둘 다 배정됐으면 다른 상권 신고(읽기만)로 대신 본다
    const far = (await (await opsApi.get("/api/v1/reports?limit=200")).json()).items.find((x: { area_id: string; zone_id: string }) => !x.zone_id.startsWith("SS"));
    if (far) expect.soft((await oApi.get(`/api/v1/reports/${far.id}`)).status(), `남의 가게 민원(${far.public_code}) 상세 403`).toBe(403);
    note("M-07", `${other} 도 이 민원에 배정됨 → 다른 상권 민원 ${far?.public_code ?? "없음"} 로 403 대조`);
  }
  await oApi.dispose();
  await opsApi.dispose();

  // 당번: 탭 → 회신 대기 → 상세 → 초안 → 고침 → 승인
  const { page: duty } = await open(browser, "duty", "상생지원단");
  // D-01 기본 탭 규칙: 주소에 탭이 있으면 그 탭이 먼저다
  await duty.goto("/m?tab=open");
  await expect(btn(duty, /^처리할 것 [\d,]+$/), "주소 tab=open → 처리할 것").toHaveAttribute("aria-pressed", "true");
  await expect(duty.getByRole("button", { pressed: true }), "눌린 탭은 하나").toHaveCount(1);
  // 주소에 탭이 없으면: 회신 대기가 있으면 '회신 대기', 없으면 '진행 중'. 방금 가게가 조치를 끝낸 이 신고가 회신 대기에 있으므로 '회신 대기'여야 한다.
  await duty.goto("/m");
  for (const t of [/^확인 필요 [\d,]+$/, /^처리할 것 [\d,]+$/, /^회신 대기 [\d,]+$/, /^끝남 [\d,]+$/]) await expect(btn(duty, t), String(t)).toBeVisible();
  await expect(btn(duty, /^회신 대기 [1-9][\d,]*$/), "목록 응답이 와서 회신 대기 숫자 ≥ 1").toBeVisible({ timeout: 15000 });
  await expect(btn(duty, /^회신 대기 [\d,]+$/), "기본 탭 = 회신 대기(회신 대기 ≥ 1)").toHaveAttribute("aria-pressed", "true");
  await expect(duty.getByRole("button", { pressed: true }), "눌린 탭은 하나").toHaveCount(1);
  await btn(duty, /^회신 대기 [\d,]+$/).click();
  const dr = row(duty, code);
  await expect(dr).toBeVisible({ timeout: 15000 });
  await dr.getByRole("button", { name: new RegExp(code) }).click();
  await expect(duty.getByRole("heading", { name: new RegExp(code) })).toBeVisible();
  await expect(duty.locator(".report-heading .classification"), "AI 칸(D-03)").toHaveText(/^(AI 분류 \(확신도 \d+%\)|규칙으로 분류)$/);
  await expect(duty.getByRole("heading", { name: "배정 가게" })).toBeVisible();
  const t1 = Date.now();
  await btn(duty, /^초안 만들기$/).click();
  const box = duty.getByLabel("회신 글");
  await expect(box).not.toHaveValue("", { timeout: 15000 });
  note("초안 ms", Date.now() - t1);
  const mark = `(QA ${kstStamp()} 확인)`;
  await box.fill((await box.inputValue()) + " " + mark);
  await btn(duty, /^회신 승인$/).click();
  const confirm = duty.getByRole("dialog", { name: /이 글로 민원인에게 회신합니다/ });
  await expect(confirm).toContainText(mark);
  await confirm.getByRole("button", { name: /^\s*회신 승인\s*$/ }).click();
  const t2 = Date.now();
  await expect(confirm).toHaveCount(0);
  await expect(duty.getByText("회신을 보냈습니다")).toBeVisible();
  await noHorizontalOverflow(duty);
  await shot(duty, "flow-roles-05-상생지원단-승인");

  // 주민: 회신 도착(5초 안) → 4칸 모두 → 만족도
  await expect(me.getByText(mark)).toBeVisible({ timeout: 10000 });
  const replyMs = Date.now() - t2;
  note("승인→주민 회신 ms", replyMs);
  expect.soft(replyMs, "승인 뒤 5초 안 회신(RT-03)").toBeLessThan(5000);
  await expect(me.locator("[data-done=true]")).toHaveCount(4);
  await expect(me.getByRole("heading", { name: /회신이 왔습니다/ })).toBeVisible();
  await btn(me, /^5\s*점$/).click();
  await expect(me.getByText(/고맙습니다/)).toBeVisible();
  await noHorizontalOverflow(me);
  await shot(me, "flow-roles-06-주민-회신만족도");
});

test("[D-09][D-12][D-11] 상생지원단: 자기 QA 민원을 고치기(재분류)·지자체 이관하기, 다른 QA 민원 숨기기", async ({ browser }) => {
  const a = await createReport(`상생지원단 재분류·이관 시험 ${kstStamp()} 가게 앞 담배 연기가 들어와요.`);
  const b = await createReport(`상생지원단 숨기기 시험 ${kstStamp()} 장난 민원입니다.`);
  const { page } = await open(browser, "duty", "상생지원단");
  await page.goto("/m");
  // 기본 탭은 '회신 대기'일 수 있다 → 새 신고는 '진행 중' 탭을 직접 눌러 찾는다
  await btn(page, /^처리할 것 [\d,]+$/).click();
  await expect(btn(page, /^처리할 것 [\d,]+$/)).toHaveAttribute("aria-pressed", "true");
  for (const [c, act] of [[a.code, "fix"], [b.code, "hide"]] as const) {
    const r = row(page, c);
    await expect(r).toBeVisible({ timeout: 15000 });
    await r.getByRole("button", { name: new RegExp(c) }).click();
    await expect(page.getByRole("heading", { name: new RegExp(c) })).toBeVisible();
    if (act === "fix") {
      await btn(page, /^분류 고치기$/).click();
      const d = page.getByRole("dialog", { name: "분류 고치기" });
      const cat = d.getByRole("combobox", { name: "유형" });
      const now = await cat.getAttribute("data-value");
      await cat.click();
      await d.locator(`[role=option][data-value="${now === "noise" ? "smoking" : "noise"}"]`).click();
      await d.getByLabel("요약").fill(`QA 재분류 ${kstStamp()}`);
      await d.getByLabel("이유").fill("QA 시험 재분류");
      const save = d.getByRole("button", { name: /^\s*저장\s*$/ });
      await expect(save).toBeEnabled({ timeout: 15000 });
      await shot(page, "flow-roles-07-상생지원단-고치기");
      await save.click();
      await expect(d).toHaveCount(0);
      await expect(page.getByText("상생지원단 수정").filter({ visible: true }).first(), "배지 '상생지원단 수정'(D-09)").toBeVisible();
      await btn(page, /^지자체 이관하기$/).click();
      const e = page.getByRole("dialog", { name: "지자체 이관하기" });
      await e.getByLabel("이유").fill("QA 시험 이관");
      await e.getByRole("button", { name: /^\s*지자체 이관하기\s*$/ }).click();
      await expect(e).toHaveCount(0);
      await expect(page.getByText("지자체 이관").filter({ visible: true }).first(), "상태 '지자체 이관'(D-12)").toBeVisible();
      await expect(btn(page, /^회신 승인$/), "이관 뒤에도 회신 승인 단추").toBeVisible();
    } else {
      await btn(page, /^민원 숨기기$/).click();
      const d = page.getByRole("dialog", { name: "민원 숨기기" });
      await expect(d.getByRole("combobox")).toBeVisible();
      await d.getByRole("button", { name: /^\s*저장\s*$/ }).click();
      await expect(d).toHaveCount(0);
      await expect(btn(page, /^민원 숨기기$/), "숨기면 처리 단추 사라짐(D-11)").toHaveCount(0);
    }
    await btn(page, /^목록으로$/).click();
  }
  await btn(page, /^처리할 것 \d+/).click();
  await expect(row(page, b.code), "숨긴 민원은 목록에서 사라짐").toHaveCount(0, { timeout: 15000 });
  // 주민 쪽: 인계·숨김 안내(R-14)
  const pub = await pwRequest.newContext({ baseURL: test.info().project.use.baseURL });
  const sa = await (await pub.get(a.statusPath)).text();
  const { page: ra } = await open(browser, null, "주민");
  await ra.goto(a.statusPath);
  await expect(ra.getByText(/지자체 이관 목록에 올렸어요/)).toBeVisible({ timeout: 10000 });
  await ra.goto(b.statusPath);
  await expect(ra.getByText(/처리하지 않기로 했습니다/)).toBeVisible({ timeout: 10000 });
  await shot(ra, "flow-roles-08-주민-숨김안내");
  expect(sa.length).toBeGreaterThan(0);
  await pub.dispose();
});

test("[O-01][O-02][O-03][O-05][O-07][O-08][D-09][D-12][G-01][G-02] 운영: 목록·필터·서랍·재분류·이관 → 지자체는 보이고 처리 단추 없음", async ({ browser }) => {
  const c = await createReport(`운영 서랍 시험 ${kstStamp()} 밤마다 야외 테이블 소음이 커요.`);
  const { page } = await open(browser, "ops", "운영");
  const api = await staffApi("ops");
  const area = await qrArea(api);
  await page.goto("/ops");
  await expect(page.getByRole("heading", { name: "운영 현황" })).toBeVisible();
  await selectArea(page, area);
  const count = page.getByRole("heading", { name: /^민원 \d{1,3}(?:,\d{3})*건$/ });
  await expect(count).toBeVisible();
  const r = row(page, c.code);
  await expect(r).toBeVisible({ timeout: 15000 });
  await expect(page.locator("body")).not.toContainText(/NaN|undefined|Infinity/);
  // 필터: 자치구 인계 체크 → 인계 건만, 풀면 원래대로
  const before = num(await count.innerText());
  const esc = page.getByRole("button", { name: /^지자체 이관 [\d,]+$/ });
  await esc.click();
  await expect(r).toHaveCount(0);
  const arts = page.getByRole("article");
  for (let i = 0; i < Math.min(await arts.count(), 10); i++) await expect(arts.nth(i)).toContainText("지자체 이관");
  await page.getByRole("button", { name: /^처리할 것 [\d,]+$/ }).click();
  await expect(count).toHaveText(new RegExp(`^민원 (${[before, before + 1, before + 2].map(fmt).join("|")})건$`));
  // 상권 바꾸기 → 다른 상권 목록, 다시 돌아오면 원래 줄
  const opts = await page.locator('[role=listbox][aria-label="상권"] [role=option]').evaluateAll(os => os.map(o => o.getAttribute("data-value")!));
  const otherArea = opts.find((v) => v !== area && v !== "all");
  if (otherArea) {
    await selectArea(page, otherArea);
    await expect(r).toHaveCount(0);
    await selectArea(page, area);
    await expect(r).toBeVisible();
  } else note("상권 선택지", opts.join(","));
  // 가상 신고 토글(숫자 대조는 30_data)
  const syn = page.getByRole("checkbox", { name: /가상 민원 \d{1,3}(?:,\d{3})*건/ });
  await expect(syn).toBeChecked();
  await syn.uncheck();
  await expect(page.locator("article .record[data-synthetic]")).toHaveCount(0, { timeout: 15000 });
  await syn.check();
  // 상세 서랍
  await r.getByRole("button", { name: new RegExp(c.code) }).click();
  const drawer = page.getByRole("dialog", { name: "민원 상세" });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole("heading", { name: new RegExp(c.code) })).toBeVisible();
  await expect(drawer.locator(".report-heading .classification")).toHaveText(/^(AI 분류 \(확신도 \d+%\)|규칙으로 분류)$/);
  await expect(drawer.getByRole("heading", { name: "배정 가게" })).toBeVisible();
  await fitsViewport(page, drawer, "운영 서랍");
  await noHorizontalOverflow(page);
  await shot(page, "flow-roles-09-운영-서랍");
  await drawer.getByRole("button", { name: /^\s*분류 고치기\s*$/ }).click();
  const fix = page.getByRole("dialog", { name: "분류 고치기" });
  await fix.getByRole("combobox", { name: "긴급도" }).click();
  await fix.getByRole("option").first().click();
  await fix.getByLabel("요약").fill(`QA 운영 재분류 ${kstStamp()}`);
  await fix.getByLabel("이유").fill("QA 시험 운영 재분류");
  await expect(fix.getByRole("button", { name: /^\s*저장\s*$/ })).toBeEnabled({ timeout: 15000 });
  await fix.getByRole("button", { name: /^\s*저장\s*$/ }).click();
  await expect(fix).toHaveCount(0);
  await expect(drawer.getByText("상생지원단 수정").first()).toBeVisible();
  await drawer.getByRole("button", { name: /^\s*지자체 이관하기\s*$/ }).click();
  const e = page.getByRole("dialog", { name: "지자체 이관하기" });
  await e.getByLabel("이유").fill("QA 시험 운영 이관");
  await e.getByRole("button", { name: /^\s*지자체 이관하기\s*$/ }).click();
  await expect(e).toHaveCount(0);
  await expect(drawer.getByText("지자체 이관").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  const id = await reportId(api, c.code);
  const d = await (await api.get(`/api/v1/reports/${id}`)).json();
  expect(d.status).toBe("escalated");
  expect(d.ai_source).toBe("human");
  await api.dispose();

  // 자치구: 인계 필터 기본 켬, 내 인계 건 보임, 처리 단추 없음, 시연 단추 없음
  const { page: gu } = await open(browser, "gu", "지자체");
  await gu.goto("/ops");
  await selectArea(gu, area);
  await expect(gu.getByRole("button", { name: /^지자체 이관 [\d,]+$/ })).toHaveAttribute("aria-pressed", "true");
  const gr = row(gu, c.code);
  await expect(gr).toBeVisible({ timeout: 15000 });
  await expect(gu.getByRole("button", { name: /^(시험 자료 초기화|이 기기를 팀 기기로|\+20시간|\+24시간)$/ })).toHaveCount(0);
  await gr.getByRole("button", { name: new RegExp(c.code) }).click();
  const gd = gu.getByRole("dialog", { name: "민원 상세" });
  await expect(gd.getByRole("heading", { name: new RegExp(c.code) })).toBeVisible();
  await fitsViewport(gu, gd, "지자체 서랍");
  await expect(gd.getByRole("button", { name: /^\s*(열람 확인|조치 완료|회신 승인|초안 만들기|분류 고치기|개인정보 가리기|민원 숨기기|지자체 이관하기|진행 안내 보내기)\s*$/ })).toHaveCount(0);
  await noHorizontalOverflow(gu);
  await shot(gu, "flow-roles-10-지자체-서랍");
  const nav = await gu.getByRole("link").allInnerTexts();
  note("지자체 메뉴", nav.join("|"));
});

test("[O-13][O-14][O-15][O-16][O-17][O-18][O-19][O-09][O-11] 운영: QR 인쇄·신호(탭·날짜·가정)·시스템·7일 리포트·시연 단추 존재만", async ({ browser }) => {
  const { page } = await open(browser, "ops", "운영");
  // QR 인쇄: QR 이 실제로 그려짐
  await page.goto("/ops/print/qr");
  const qr = page.locator(".proof canvas").first();
  await expect(qr).toBeVisible();
  const box = await qr.boundingBox();
  expect(box!.width, "QR 크기").toBeGreaterThan(60);
  await expect(page.getByText(/112/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /인쇄/ })).toBeVisible();
  await noHorizontalOverflow(page);
  await shot(page, "flow-roles-11-QR인쇄");
  // 신호
  await page.goto("/ops/signal");
  await expect(page.getByRole("heading", { name: "민원 위험도" })).toBeVisible();
  await expect(page.locator(".signal-info dl").filter({ hasText: /수집 \d\d:\d\d\s*서울시 자료 기준 \d\d:\d\d/ })).toBeVisible({ timeout: 20000 });
  const cellRe = /\d+시.*\d+(\.\d)?점/;
  for (const t of ["15시 예보", "지금"]) {
    await btn(page, t).click();
    await expect(btn(page, t)).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: cellRe }).first().or(page.getByText(/신호 자료가 없습니다|15시 예보는/).first())).toBeVisible();
    note(`오늘 '${t}' 칸 수(${kstStamp()})`, await page.getByRole("button", { name: cellRe }).count());
  }
  const cell = page.getByRole("button", { name: cellRe }).first();
  await expect(cell).toBeVisible();
  await cell.click();
  await expect(page.getByRole("table").first()).toBeVisible();
  await expect(page.locator(".basis tbody tr").filter({ hasText: "날씨 보정" }).getByText(/^×\d+(?:\.\d+)?$/)).toBeVisible();
  await page.getByText("계산식 보기").click();
  await expect(page.getByText(/점수 = \(/)).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "닫기" }).click();
  // 가정 바꿔 보기
  const wi = page.getByText("가정 바꿔 보기");
  if (await wi.count()) {
    await wi.click();
    await page.getByLabel(/기온/).fill("3");
    await btn(page, "적용").click();
    await expect(btn(page, "가정 끄기")).toBeVisible({ timeout: 15000 });
    await shot(page, "flow-roles-12-신호-가정");
    await btn(page, "가정 끄기").click();
    await expect(btn(page, "가정 끄기")).toHaveCount(0);
  } else note("가정 바꿔 보기", "스위치 꺼짐(접기 없음)");
  // 예보 대 실제
  const cmp = btn(page, "예보 대 실제");
  if (await cmp.count()) {
    await cmp.click();
    await expect(page.locator(".compare .summary-strip > div").filter({ hasText: /^맞음 \d+칸\s*\d+칸 중$/ })).toBeVisible({ timeout: 15000 });
  }
  // 날짜 바꾸기(어제)
  await btn(page, "15시 예보").click();
  await page.getByLabel("날짜").fill(kstDay(-1));
  await expect(page.getByRole("button", { name: cellRe }).first().or(page.getByText("신호 자료가 없습니다"))).toBeVisible({ timeout: 15000 });
  note("어제 15시 예보 칸 수", await page.getByRole("button", { name: cellRe }).count());
  await noHorizontalOverflow(page);
  await shot(page, "flow-roles-13-신호-어제");
  // 시스템
  await page.goto("/ops/system");
  await expect(page.locator(".stats .health").filter({ hasText: /^(정상|일부 저하)$/ })).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole("table").first()).toBeVisible();
  await expect(page.locator("main")).toContainText(/수집/);
  await expect(page.locator("main")).toContainText(/예약/);
  await noHorizontalOverflow(page);
  await shot(page, "flow-roles-14-시스템");
  // 7일 리포트 + 시연 단추는 있는지·켜졌는지만(누르지 않음)
  await page.goto("/ops?status=all");
  const rep = btn(page, "최근 7일 리포트");
  await expect(rep).toBeVisible({ timeout: 20000 });
  await rep.click();
  const dlg = page.getByRole("dialog", { name: "최근 7일 리포트" });
  await expect(dlg.getByRole("table")).toBeVisible();
  await fitsViewport(page, dlg, "7일 리포트 대화상자");
  await expect(dlg).toContainText(/\d{1,2}월 \d{1,2}일\([일월화수목금토]\) ~ \d{1,2}월 \d{1,2}일\([일월화수목금토]\)[\s\S]*기간 7일\s*범위 (?:전체 상권|상권 \d+곳 합계)/);
  await noHorizontalOverflow(page);
  await shot(page, "flow-roles-15-7일리포트");
  await dlg.getByRole("button", { name: /^\s*닫기\s*$/ }).click();
  await expect(dlg).toHaveCount(0);
  const me = await (await (await staffApi("ops")).get("/api/v1/me")).json();
  if (me.demo_mode) {
    await page.locator(".more summary").click();
    await expect(btn(page, "시험 자료 초기화")).toBeEnabled();
    // 시연 신고 줄(이 상권에 있을 때만): +20/+24/되돌리기 단추가 켜져 있는지만 본다(누르지 않음)
    await page.locator(".more summary").click();
    const n = await page.locator(".record[data-demo]").count();
    note("시연 민원 줄 수(첫 상권)", n);
    if (n) {
      await page.locator(".record[data-demo]").first().click();
      await page.locator(".time-tools summary").click();
      await expect(btn(page, "+20시간").first()).toBeEnabled();
      await expect(btn(page, "+24시간").first()).toBeEnabled();
    }
  }
  note("시연 모드", me.demo_mode);
});
