import { test, expect, type Page } from "@playwright/test";
import { assertClean, open, shot, staffApi } from "./helpers";
import { psql } from "./paths";
import { category } from "../../web/src/lib/labels";
import { axes } from "../../web/src/lib/ops-labels";
import { btn, note, qrArea, selectArea, sleep, kstDay, num, fmt, numRe } from "./helpers_flow";
// 데이터 정합성: 화면 숫자 = 같은 순간 API = DB 직접 집계. 다른 작업자가 신고를 만들어 어긋나면 한 번 다시 잰다.
test.afterEach(() => assertClean());

const H = { "X-Requested-With": "dalbit-web" };
type Ratio = { num: number; den: number };
// 직원 화면은 1,000 이상에 천 단위 쉼표(P6c) → 기대 글자도 같은 형식으로 만든다
const ratioText = (v: Ratio) => (v.den ? `${fmt(v.den)}건 중 ${fmt(v.num)}건` : "자료 없음");
const CAT: Record<string, string> = category;
const axesByLabel = Object.fromEntries(Object.entries(axes).map(([key, label]) => [label, key]));

/** 같은 순간 재기를 두 번까지: f() 가 [화면, 기대]를 돌려주면 같을 때까지 한 번 더 */
async function settle<T>(f: () => Promise<[T, T]>, label: string) {
  let [a, b] = await f();
  if (JSON.stringify(a) !== JSON.stringify(b)) {
    note(`${label} 1차 어긋남`, `${JSON.stringify(a)} vs ${JSON.stringify(b)}`);
    await sleep(7000);
    [a, b] = await f();
  }
  expect.soft<unknown>(a, label).toEqual(b);
}

async function bars(p: Page, name: string): Promise<Record<string, number>> {
  const sec = p.locator("section").filter({ has: p.getByRole("heading", { name, exact: true }) }).last();
  const items = await sec.evaluate((el) =>
    [...el.querySelectorAll("b")].map((b) => [b.parentElement?.querySelector("span")?.textContent ?? "", b.textContent ?? ""] as [string, string]),
  );
  // 막대 숫자도 쉼표가 붙을 수 있다 → 숫자로 바꿔 API count 와 비교
  return Object.fromEntries(items.map(([k, v]) => [k, num(v)]));
}
/** 시간대 막대(P10): 24칸 모두 role=img, aria-label 'N시 M건'. 숫자 글자는 최고점 하나뿐이라 aria-label 로 읽는다 */
async function hourBars(p: Page, name: string): Promise<Record<string, number>> {
  const sec = p.locator("section").filter({ has: p.getByRole("heading", { name, exact: true }) }).last();
  const labels = await sec.locator('[role="img"][aria-label]').evaluateAll((els) => els.map((e) => e.getAttribute("aria-label") ?? ""));
  return Object.fromEntries(
    labels.map((l) => /^(\d{1,2})시 ([\d,]+)건$/.exec(l)).filter((m): m is RegExpExecArray => !!m).map((m) => [`${m[1]}시`, num(m[2])]),
  );
}
/** /ops 지표 카드(P6d): 큰 값은 정수 %, 보조 글은 'N건 중 M건'. 분모 0이면 '—'·'집계 대상 없음' */
async function ratioOnPage(p: Page, name: string) {
  const card = p.locator(".ratio").filter({ has: p.getByText(name, { exact: true }) }).first();
  const v = card.locator(".ratio-value");
  if (await v.count()) return { pct: (await v.locator("b").innerText()).trim(), detail: (await v.locator("small").innerText()).trim() };
  return { pct: "", detail: (await card.locator("b").innerText()).trim() };
}
const cardRatio = (v: Ratio) =>
  v.den ? { pct: `${Math.round((100 * v.num) / v.den)}%`, detail: ratioText(v) } : { pct: "—", detail: "집계 대상 없음" };

test("[DATA-01][DATA-04][O-07][O-08][O-02] /ops 숫자 = /metrics/summary = DB, 가상 신고 토글 차이 = 합성 수 = /about/data", async ({ browser }) => {
  const api = await staffApi("ops");
  const area = await qrArea(api);
  const { page } = await open(browser, "ops", "운영");
  await page.goto("/ops");
  await selectArea(page, area);
  const syn = page.getByRole("checkbox", { name: /가상 신고 \d{1,3}(?:,\d{3})*건/ });
  await expect(syn).toBeVisible({ timeout: 20000 });
  await expect(page.getByText("처리율", { exact: true }).first()).toBeVisible();

  const metrics = async (inc: boolean) => (await (await api.get(`/api/v1/metrics/summary?include_synthetic=${inc}`, { headers: H })).json());
  for (const inc of [true, false]) {
    if (!inc) await syn.uncheck();
    await sleep(1500);
    await settle(async () => {
      const ui = {
        processed: await ratioOnPage(page, "처리율"),
        reply24: await ratioOnPage(page, "24시간 안 회신"),
        cats: await bars(page, "유형별 신고"),
        hours: await hourBars(page, "시간대별 신고"),
      };
      const m = await metrics(inc);
      const want = {
        processed: cardRatio(m.processed),
        reply24: cardRatio(m.reply_within_24h),
        cats: Object.fromEntries(m.by_category.map((x: { category: string; count: number }) => [CAT[x.category] ?? x.category, x.count])),
        hours: Object.fromEntries(m.by_hour.map((x: { hour: number; count: number }) => [`${x.hour}시`, x.count])),
      };
      return [ui, want];
    }, `화면 지표 = API (include_synthetic=${inc})`);
    // API 안에서도 맞는지: 유형별 합 = 시간대별 합 = 받은 건수
    const m = await metrics(inc);
    const sum = (a: { count: number }[]) => a.reduce((s, x) => s + x.count, 0);
    expect.soft(sum(m.by_category), "유형별 합 = received").toBe(m.received);
    expect.soft(sum(m.by_hour), "시간대별 합 = received").toBe(m.received);
    // DB 직접 집계(지표와 같은 조건, 최근 15일)
    await settle(async () => {
      const db = Number(
        psql(
          `select count(*) from app.reports r where r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden' and r.created_at >= now() - interval '15 days' and (${inc} or not r.is_synthetic)`,
        ),
      );
      return [(await metrics(inc)).received, db];
    }, `received = DB (include_synthetic=${inc})`);
    await shot(page, `flow-data-ops-synthetic-${inc}`);
  }
  await syn.check();
  // 켬 − 끔 = 합성 수, 화면 체크박스 글자 = 합성 수, /about/data 합성 수
  await settle(async () => {
    const [on, off] = [await metrics(true), await metrics(false)];
    return [on.received - off.received, on.synthetic_count];
  }, "켬 − 끔 = synthetic_count(DATA-04)");
  const on = await metrics(true);
  await expect.soft(syn, "체크박스 글자 = synthetic_count").toHaveAccessibleName(new RegExp(`가상 신고 ${fmt(on.synthetic_count)}건`));
  const pub = await (await api.get("/api/v1/public/data-sources")).json();
  const dbSyn = psql("select count(*) from app.reports where is_synthetic and archived_at is null");
  const dbSyn15 = psql("select count(*) from app.reports where is_synthetic and archived_at is null and status <> 'hidden' and not is_test and not is_sandbox and created_at >= now() - interval '15 days'");
  note("합성 수", `about/data=${pub.synthetic_report_count} · ops(15일)=${on.synthetic_count} · DB 전체=${dbSyn} · DB 15일=${dbSyn15}`);
  const { page: about } = await open(browser, null, "공개");
  await about.goto("/about/data");
  await expect(about.locator("main")).toContainText(new RegExp(`가상 신고 ${numRe(pub.synthetic_report_count)}건`));
  // /about/data는 보관 안 된 합성 신고 전체, 운영 화면은 최근 15일 창만 센다. 시드 뒤 날이 지나면 둘은 달라진다(12/17: 120 대 118).
  // 그래서 각각을 같은 조건의 DB 값과 맞춘다(둘을 서로 같다고 단언하지 않는다).
  expect.soft(pub.synthetic_report_count, "/about/data 합성 수 = DB 보관 전 합성 전체(DATA-04)").toBe(Number(dbSyn));
  expect.soft(on.synthetic_count, "운영 화면 합성 수 = DB 최근 15일 합성(DATA-04)").toBe(Number(dbSyn15));

  // 목록 줄 수: 화면 '신고 n건' = API 목록(같은 상권, 합성 포함)
  await settle(async () => {
    const ui = num(await page.getByRole("button", { name: /^전체 [\d,]+$/ }).innerText());
    const list = await (await api.get("/api/v1/reports?limit=200&include_synthetic=true", { headers: H })).json();
    return [ui, list.items.filter((x: { area_id: string }) => x.area_id === area).length];
  }, "화면 '신고 n건' = API 목록(상권)");
  await api.dispose();
});

test("[DATA-05][D-01] 당번 탭 숫자 = counts = 탭별 목록 줄 수", async ({ browser }) => {
  const api = await staffApi("duty");
  const { page } = await open(browser, "duty", "당번");
  await page.goto("/m");
  await expect(btn(page, /^처리할 것 \d+/)).toBeVisible({ timeout: 20000 });
  await sleep(1500);
  const tabs = { review: /^확인 필요 \d+/, open: /^처리할 것 \d+/, awaiting_reply: /^회신 대기 \d+/, done: /^끝남 \d+/ } as const;
  await settle(async () => {
    // 같은 순간: 화면이 다음에 받는 목록 응답의 counts 와 그 응답이 그린 탭 숫자를 비교한다(다른 작업자가 계속 신고를 만들어도 경쟁 없음)
    const resp = await page.waitForResponse((r) => /\/api\/v1\/reports\?/.test(r.url()) && r.request().method() === "GET" && r.ok(), { timeout: 15000 });
    const c = (await resp.json()).counts;
    await sleep(400);
    const ui: Record<string, number> = {};
    for (const [k, re] of Object.entries(tabs)) ui[k] = num(await btn(page, re).innerText(), true);
    return [ui, { review: c.review, open: c.open, awaiting_reply: c.awaiting_reply, done: c.done }];
  }, "탭 숫자 = 화면이 받은 API counts");
  // 그 counts 가 서버의 새 응답과도 맞는지(참고: 다른 작업자 신고로 ±몇 건 움직일 수 있음)
  note("API counts(지금)", JSON.stringify((await (await api.get("/api/v1/reports?limit=1", { headers: H })).json()).counts));
  for (const k of Object.keys(tabs)) {
    const j = await (await api.get(`/api/v1/reports?tab=${k}&limit=200`, { headers: H })).json();
    if (j.counts[k] <= 200) expect.soft(j.items.length, `탭 ${k} 줄 수 = counts`).toBe(j.counts[k]);
    else note(`탭 ${k}`, `counts ${j.counts[k]} > 200(목록 한도) — 줄 수 대조 생략`);
    await sleep(1100);
  }
  await api.dispose();
});

test("[DATA-02][O-09] 7일 리포트 화면 표 = /metrics/report = DB", async ({ browser }) => {
  const api = await staffApi("ops");
  const { page } = await open(browser, "ops", "운영");
  await page.goto("/ops");
  await btn(page, "최근 7일 리포트").click();
  const dlg = page.getByRole("dialog", { name: "최근 7일 리포트" });
  await expect(dlg.getByRole("table")).toBeVisible();
  const [from, to] = await dlg.locator(".week-period time").evaluateAll(nodes => nodes.map(el => el.getAttribute("datetime")!));
  expect.soft(to, "기간 끝 = 오늘(한국)").toBe(kstDay());
  const cells = async (name: string) => (await dlg.getByRole("row").filter({ hasText: name }).first().getByRole("cell").last().innerText()).trim();
  const body = await (await api.get(`/api/v1/metrics/report?from=${from}&to=${to}`, { headers: H })).json();
  const m = body.metrics;
  expect.soft(await cells("접수"), "접수").toBe(`${fmt(m.received)}건`);
  for (const [name, ratio] of [["처리율", m.processed], ["24시간 안 회신", m.reply_within_24h]] as const) {
    const cell = dlg.getByRole("row").filter({ hasText: name }).getByRole("cell").last();
    const expected = cardRatio(ratio);
    await expect.soft(cell.locator("b"), name).toHaveText(expected.pct);
    await expect.soft(cell.locator("small"), `${name} 건수`).toHaveText(expected.detail);
  }
  if (m.include_synthetic) await expect.soft(dlg).toContainText(`가상 신고 ${fmt(m.synthetic_count)}건`);
  const narrative = dlg.getByRole("heading", { name: /^요약$/ });
  if (await narrative.count()) {
    const text = await dlg.locator("section").last().innerText();
    for (const n of (text.match(/\d{1,3}(?:,\d{3})+(?=건)|\d+(?=건)/g) ?? []).map((x) => x.replace(/,/g, ""))) expect.soft([m.received, m.processed.num, m.processed.den, m.reply_within_24h.num, m.reply_within_24h.den, m.synthetic_count, m.ack_on_time?.num, m.ack_on_time?.den, m.action_on_time?.num, m.action_on_time?.den, m.escalated, ...[...(m.by_category ?? []), ...(m.by_hour ?? [])].map((x: { count: number }) => x.count)].map(String), `문장 속 숫자 ${n}건이 표·API에 있음`).toContain(n);
  }
  const db = Number(
    psql(
      `select count(*) from app.reports r where r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden' and r.created_at >= ('${from}'::date::timestamp at time zone 'Asia/Seoul') and r.created_at < (('${to}'::date + 1)::timestamp at time zone 'Asia/Seoul') and (${!!m.include_synthetic} or not r.is_synthetic)`,
    ),
  );
  note("7일 접수", `화면·API ${m.received} · DB ${db}`);
  if (db !== m.received) {
    await sleep(5000);
    const again = (await (await api.get(`/api/v1/metrics/report?from=${from}&to=${to}`, { headers: H })).json()).metrics.received;
    expect.soft(again, "7일 접수 = DB").toBe(Number(psql(`select count(*) from app.reports r where r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden' and r.created_at >= ('${from}'::date::timestamp at time zone 'Asia/Seoul') and r.created_at < (('${to}'::date + 1)::timestamp at time zone 'Asia/Seoul') and (${!!m.include_synthetic} or not r.is_synthetic)`)));
  }
  await shot(page, "flow-data-7일리포트");
  await api.dispose();
});

test("[DATA-03][O-15] /ops/signal 칸 점수 = 근거 표 = API, 다시 계산해도 같음", async ({ browser }) => {
  const api = await staffApi("ops");
  const { page } = await open(browser, "ops", "운영");
  await page.goto("/ops/signal");
  await btn(page, "지금").click();
  const cellRe = /\d+시.*\d+(\.\d)?점/;
  const cells = page.getByRole("button", { name: cellRe });
  await expect(cells.first()).toBeVisible({ timeout: 20000 });
  const area = await page.getByRole("combobox", { name: "상권" }).getAttribute("data-value");
  const board = await (await api.get(`/api/v1/signals?area=${area}&date=${await page.getByLabel("날짜").inputValue()}&run=live`, { headers: H })).json();
  const n = await cells.count();
  const pick = [0, Math.floor(n / 2), n - 1];
  for (const i of pick) {
    await cells.nth(i).click();
    const basis = page.locator(".basis"); // 근거 카드(이름 없는 section)
    const head = (await basis.getByRole("heading", { level: 2 }).innerText()).trim();
    const [, zname, hour] = head.match(/^(.+) · (\d+)시$/)!;
    const zone = board.zones.find((z: { name: string }) => z.name === zname);
    const c = board.cells.find((x: { zone_id: string; hour: number }) => x.zone_id === zone.id && x.hour === Number(hour));
    // 칸 단추 점수 = 근거 카드 점수 = API
    const cellScore = (await cells.nth(i).innerText()).match(/(\d+(\.\d)?)점/)![1];
    const cardScore = (await basis.innerText()).match(/(\d+(\.\d)?)점/)![1];
    expect.soft(Number(cellScore), `${head} 칸=카드`).toBe(Number(cardScore));
    expect.soft(Number(cardScore), `${head} 카드=API`).toBe(c.score);
    // 근거 제목의 시각 도움말과 신호 칩 — 자정~6시는 다음 날 월일·요일, 신호 색 이름, 점수 소수 한 자리
    const d = new Date(board.date + "T00:00:00Z");
    if (Number(hour) < 6) d.setUTCDate(d.getUTCDate() + 1);
    const lv = ({ green: "초록", yellow: "노랑", red: "빨강" } as Record<string, string>)[c.level];
    const when = `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일(${"일월화수목금토"[d.getUTCDay()]}) ${Number(hour)}시`;
    await expect.soft(basis.getByRole("heading", { level: 2 })).toHaveAttribute("title", when);
    const first = `${lv} ${c.score.toFixed(1)}점`;
    await expect.soft(basis.locator("p .light"), `${head} 근거 칩`).toBeVisible();
    await expect.soft(basis.locator("p .light"), `${head} 근거 칩`).toHaveText(first);
    // 표 = API components
    const rows = basis.locator("thead tr, tbody tr:nth-child(-n+3)");
    const tbl: string[][] = [];
    for (let j = 1; j < (await rows.count()); j++) tbl.push((await rows.nth(j).locator("td:first-child, td[data-label=점수], td[data-label=가중치]").allInnerTexts()).map((s) => s.trim()));
    const comps = Object.values(c.components) as { score: number | null; weight: number }[];
    // 표 줄 이름(인구·주거·소음)으로 API 축을 찾아 비교(순서 무관)
    const ax = axesByLabel;
    // 화면은 점수를 소수 한 자리로 쓴다(16 → "16.0", P6c) → 글자가 아니라 숫자로 비교한다. API 점수는 소수 한 자리 이하라 반올림 차이 없음
    const cellNum = (s: string) => (s === "—" ? "—" : s === "제외" ? "제외" : num(s));
    expect.soft(Object.fromEntries(tbl.map((r) => [r[0], [cellNum(r[1]), cellNum(r[2])]])), `${head} 표 점수·가중치 = API`).toEqual(
      Object.fromEntries(tbl.map((r) => { const x = c.components[ax[r[0]]] ?? { score: NaN, weight: NaN }; return [r[0], [x.score == null ? "—" : x.score, x.score == null && x.weight === 0 ? "제외" : x.weight]]; })),
    );
    // 다시 계산: (가중치 × 축 점수 합) × 날씨 → 소수 첫째 자리
    const raw = comps.reduce((s, x) => s + (x.score == null ? 0 : x.weight * x.score), 0) * c.weather_multiplier.value;
    expect.soft(Math.abs(Math.round(raw * 10) / 10 - c.score), `${head} 다시 계산 ${raw.toFixed(2)} vs ${c.score}`).toBeLessThanOrEqual(0.11);
    // 등 색 = 문턱
    const want = c.score >= board.thresholds.red ? "red" : c.score >= board.thresholds.yellow ? "yellow" : "green";
    expect.soft(c.level, `${head} 등 색`).toBe(want);
  }
  await shot(page, "flow-data-신호근거");
  await api.dispose();
});
