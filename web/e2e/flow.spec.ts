import { test, expect, type Page, type Locator } from "@playwright/test";
const report = "/r/h3Nc8sYd1QeK6uWa";
const text = "가게 앞에 쓰레기가 쌓였어요.";
const button = (p: Page, name: string) =>
  p.getByRole("button", { name, exact: true });
async function send(p: Page, scenario = "") {
  await p.goto(report + scenario);
  await p.getByRole("textbox").fill(text);
  await button(p, "보내기").click();
}
async function receipt(p: Page) {
  await send(p);
  await p.getByRole("link", { name: "내 민원 보기" }).click();
  await expect(p.locator(".steps")).toBeVisible();
}
async function byKey(p: Page, l: Locator) {
  await expect(l).toBeVisible();
  for (let i = 0; i < 65; i++) {
    if (await l.evaluate((el) => el === document.activeElement)) {
      expect(
        await l.evaluate((el) => el.matches(":focus-visible")),
      ).toBeTruthy();
      return;
    }
    await p.keyboard.press("Tab");
  }
  throw Error("키보드로 접근하지 못했습니다: " + l);
}
async function approve(p: Page, keyboard = false) {
  await p.goto("/m");
  const press = async (l: Locator) => {
    if (keyboard) {
      await byKey(p, l);
      await p.keyboard.press("Enter");
    } else await l.click();
  };
  await press(p.locator("article .record").filter({ hasText: "SS2-K7QM" }));
  await press(button(p, "열람 확인"));
  await press(button(p, "조치 완료"));
  await press(button(p, "정리함"));
  await expect(p.getByRole("dialog")).toHaveCount(0);
  await press(button(p, "초안 만들기"));
  const box = p.getByLabel("회신 글");
  await expect(box).not.toHaveValue("");
  if (keyboard) {
    await byKey(p, box);
    await p.keyboard.press("ControlOrMeta+End");
    await p.keyboard.insertText(" 감사합니다.");
  } else
    await box.fill(
      (await box.inputValue()).replace("고맙습니다", "감사합니다"),
    );
  await press(button(p, "회신 승인"));
  const dialog = p.getByRole("dialog");
  await expect(dialog).toContainText("이 글로 민원인에게 회신합니다");
  await press(dialog.getByRole("button", { name: "회신 승인" }));
  await expect(dialog).toHaveCount(0);
  await expect(p.locator(".details .reply")).toContainText("감사합니다");
}
function requests(p: Page, pattern: RegExp) {
  const keys: string[] = [];
  p.on("request", (r) => {
    if (pattern.test(r.url())) keys.push(r.headers()["idempotency-key"] ?? "");
  });
  return keys;
}
test("E01 접수증과 한 번만 분류", async ({ page: p }) => {
  const calls = requests(p, /\/classify\?/);
  await send(p);
  await expect(p.locator(".receipt-code").filter({hasText:"SS2-K7QM"})).toBeVisible();
  await expect(p.locator("main")).toContainText("성수카페거리 2구역");
  await expect(p.locator("main")).toContainText("12월 19일(토) 21:40까지");
  await expect.poll(() => calls.length).toBe(1);
  expect(
    await p.evaluate(() =>
      localStorage.getItem("dalbit.draft.h3Nc8sYd1QeK6uWa"),
    ),
  ).toBeNull();
});
test("민원인 접수 후 열린 운영 화면의 처리할 것에 새 민원이 들어온다", async ({ page, context }) => {
  await page.goto(report);
  await expect(page.getByRole("textbox")).toBeVisible();
  await page.evaluate(() => localStorage.setItem("dalbit.mock.reports", "[]"));
  const ops = await context.newPage();
  await ops.goto("/ops");
  const active = ops.locator('.queue [aria-pressed="true"]');
  await expect(active).toHaveText("처리할 것 0");
  await expect(ops.locator(".queue-empty")).toContainText("아직 들어온 민원이 없습니다");
  await page.getByRole("textbox").fill(text);
  await button(page, "보내기").click();
  await expect(page.locator(".receipt-code")).toContainText("SS2-K7QM");
  await expect(ops.locator(".queue article")).toHaveCount(1, { timeout: 10000 });
  await expect(active).toHaveText("처리할 것 1");
  await expect(ops.locator(".queue article")).toContainText("SS2-K7QM");
});
test("E02 두 번 눌러도 한 건", async ({ page: p }) => {
  const calls = requests(p, /public\/reports$/);
  await p.goto(report);
  await p.getByRole("textbox").fill(text);
  await button(p, "보내기").dblclick();
  await expect(p.getByText("내 민원 보기")).toBeVisible();
  expect(calls).toHaveLength(1);
});
test("E03 접수 단계만 채움, 원문 없음", async ({ page: p }) => {
  await receipt(p);
  await expect(p.locator(".steps li")).toHaveCount(4);
  await expect(p.locator("[data-done=true]")).toHaveCount(1);
  await expect(p.locator("[data-done=true]")).toContainText("접수");
  await expect(p.locator("body")).not.toContainText(text);
});
test("E04 승인 뒤 회신 도착과 폴링 정지", async ({ page: p, context }) => {
  const calls = requests(p, /public\/reports\/[^/]+\?t=/);
  await receipt(p);
  const staff = await context.newPage();
  await approve(staff);
  await p.bringToFront();
  await expect(p.locator(".reply")).toContainText("감사합니다");
  const n = calls.length;
  expect(n).toBeGreaterThan(1);
  await p.waitForTimeout(3500);
  expect(calls).toHaveLength(n);
  await button(p, "5점").click();
  await expect(p.getByText("고맙습니다", { exact: true })).toBeVisible();
});
test("E05 가게 제한과 10초 되돌리기", async ({ page: p }) => {
  await p.goto("/m?mock=merchant");
  await button(p, "열람 확인").first().click();
  const undo = button(p, "되돌리기");
  await expect(undo).toBeVisible();
  await expect(
    p.getByRole("button", { name: /회신 승인|민원 숨기기|분류 고치기/ }),
  ).toHaveCount(0);
  await undo.click();
  await expect(undo).toHaveCount(0);
  await button(p, "열람 확인").first().click();
  await expect(undo).toBeVisible();
  await p.waitForTimeout(8800);
  await expect(undo).toBeVisible();
  await expect(undo).toHaveCount(0, { timeout: 2500 });
});
test("E06 한 건만 시연 시간 이동", async ({ page: p }) => {
  await p.goto("/ops?status=all");
  const other = p.locator("article").filter({ hasText: "SS2-K7QM" });
  const before = await other.innerText();
  await p.locator("article .record").filter({ hasText: "SS2-D3M0" }).click();
  const item = p.locator("dialog.drawer");
  await item.locator(".time-tools summary").click();
  await button(p, "+20시간").click();
  await expect(item).toContainText("가상 민원 · 시간 이동 +20시간");
  await expect(item.locator(".deadline .yellow").last()).toContainText("남음");
  await button(p, "+24시간").click();
  await expect(item).toContainText("지자체 이관");
  await button(p, "되돌리기").click();
  // 되돌림이 반영되기 전에는 .shift 배지가 둘(가상 민원·지자체에 넘김)이라, 먼저 넘김 배지가 사라지길 기다린다.
  await expect(item.getByText("지자체에 넘김")).toHaveCount(0);
  await expect(item.locator(".shift")).not.toContainText("시간 이동");
  // 상세 화면에는 "지자체 이관하기" 단추가 늘 있으므로, 상태 이름과 같은 글자만 센다.
  await expect(item.getByText("지자체 이관", { exact: true })).toHaveCount(0);
  expect(await other.innerText()).toBe(before);
});
test("E07 신호 근거 일치", async ({ page: p }) => {
  await p.goto("/ops/signal");
  const meta = p.locator(".signal-info .meta-list > div");
  for (const [label, time] of [["수집", "14:55"], ["서울시 자료 기준", "14:30"]]) {
    const pair = meta.filter({ has: p.getByText(label, { exact: true }) });
    await expect(pair.locator("dt")).toBeVisible();
    await expect(pair.getByText(time, { exact: true })).toBeVisible();
  }
  const cell = p.locator(".cell").nth(4);
  await cell.click();
  const score = await cell.locator("strong").innerText();
  await expect(p.locator(".basis p").first()).toContainText(score);
  await expect(p.locator(".basis")).toContainText("멈춘 센서");
});
test("E08 가정값 새로 고침", async ({ page: p }) => {
  await p.goto("/ops/signal");
  await p.getByText("가정 바꿔 보기").click();
  await button(p, "적용").click();
  await expect(p.locator(".hatch")).toBeVisible();
  await expect(p.locator(".signal-info")).toContainText("가정값");
  await p.reload();
  await expect(p.locator(".basis")).toBeVisible();
  await expect(p.locator(".hatch")).toHaveCount(0);
});
test("E09 오류 5종과 오프라인 재전송 키", async ({ page: p }) => {
  for (const [sc, msg] of [
    ["invalid_qr", "QR을 다시"],
    ["too_long", "500자 안"],
    ["ratelimit", "2분 뒤"],
    ["offline", "인터넷 연결"],
    ["error", "잠시 문제가"],
  ]) {
    if (["too_long", "ratelimit"].includes(sc)) await send(p, "?mock=" + sc);
    else await p.goto(report + "?mock=" + sc);
    await expect(p.locator("main").getByRole("alert")).toContainText(msg);
  }
  const calls = requests(p, /public\/reports$/);
  await send(p, "?mock=offline_send");
  await expect(p.locator("main").getByRole("alert")).toContainText(
    "인터넷 연결",
  );
  await expect(p.getByRole("textbox")).toHaveValue(text);
  await p.evaluate(() => history.replaceState(null, "", location.pathname));
  await button(p, "다시 보내기").click();
  await expect(p.getByText("내 민원 보기")).toBeVisible();
  expect(calls).toHaveLength(2);
  expect(calls[0]).toMatch(/^[0-9a-f-]{36}$/);
  expect(calls[1]).toBe(calls[0]);
});
test("E10 빈 목록과 분모 0", async ({ page: p }) => {
  await p.goto("/ops?mock=empty");
  await expect(p.getByText("아직 들어온 민원이 없습니다", {exact:true})).toBeVisible();
  await expect(p.locator(".queue-empty a")).toHaveAttribute("href", /\/ops\/print\/qr\?area=.+/);
  await expect(p.locator(".ratios")).toContainText("—집계 대상 없음");
  await expect(p.locator("body")).not.toContainText(/Infinity|NaN/);
  await p.goto("/m?mock=empty");
  await expect(p.locator(".first-report")).toContainText("아직 들어온 민원이 없습니다");
  await expect(p.locator(".first-report a")).toHaveCount(0);
  await p.evaluate(() =>
    localStorage.setItem("dalbit.mock.role", JSON.stringify("merchant")),
  );
  await p.goto("/m?mock=empty");
  await expect(p.getByText("지금 할 일이 없습니다")).toBeVisible();
});
test("E11 미인증", async ({ page: p }) => {
  await p.goto("/ops?mock=unauth");
  await expect(p).toHaveURL(/\/login\?next=%2Fops/);
});
test("E12 긴급 전화", async ({ page: p }) => {
  await send(p, "?mock=emergency");
  for (const n of ["112", "119"])
    await expect(
      p.locator("main").getByRole("alert").locator(`a[href="tel:${n}"]`),
    ).toBeVisible();
  await p.getByText("내 민원 보기").click();
  await expect(p.locator(".steps")).toBeVisible();
});
test("E13 출처 원문", async ({ page: p }) => {
  await p.goto("/about/data");
  await expect(
    p.getByText("서울특별시·KT, 서울시 통신데이터", { exact: true }),
  ).toBeVisible();
});
test("E16 키보드 민원과 상생지원단 승인", async ({ page: p }) => {
  await p.goto(report);
  await byKey(p, p.getByRole("textbox"));
  await p.keyboard.insertText(text);
  await byKey(p, button(p, "보내기"));
  await p.keyboard.press("Enter");
  await expect(p.getByText("내 민원 보기")).toBeVisible();
  await approve(p, true);
});
test("E17 움직임 줄이기와 서랍 중단", async ({ page: p }) => {
  await p.emulateMedia({ reducedMotion: "reduce" });
  await p.goto("/ops");
  const row = p.locator("article .record").first();
  await row.click();
  await expect(p.getByRole("dialog")).toBeVisible();
  expect(await p.evaluate(() => document.getAnimations().length)).toBe(0);
  await p.keyboard.press("Escape");
  await expect(p.getByRole("dialog")).toHaveCount(0);
  await row.click();
  await expect(p.getByRole("dialog")).toBeVisible();
});
test("E19 숨김 30초 동안 정지, 복귀 즉시 한 번", async ({ page: p }) => {
  const calls = requests(p, /public\/reports\/[^/]+\?t=/);
  await receipt(p);
  await expect.poll(() => calls.length).toBe(2);
  const change = (hidden: boolean) =>
    p.evaluate((v) => {
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        value: v ? "hidden" : "visible",
      });
      Object.defineProperty(document, "hidden", {
        configurable: true,
        value: v,
      });
      document.dispatchEvent(new Event("visibilitychange", { bubbles: true }));
    }, hidden);
  await change(true);
  const n = calls.length;
  await p.waitForTimeout(30000);
  expect(calls.length).toBe(n);
  await change(false);
  await p.waitForTimeout(750);
  expect(calls.length).toBe(n + 1);
});

test("B-07 304 응답이 이어져도 '내 민원'의 남은 시간이 흘러간다", async ({ page: p }) => {
  await p.clock.install();
  await p.addInitScript(() => localStorage.setItem("dalbit.mock", "clock"));
  await receipt(p);
  await expect(p.getByText("1일 남음")).toBeVisible();
  await p.waitForResponse((r) => r.url().includes("/public/reports/") && r.status() === 304);
  await p.clock.fastForward(5 * 60 * 1000);
  await expect(p.getByText(/^23시간 5[0-5]분 남음$/)).toBeVisible();
});
test("B-08 주소 복사를 눌러도 포커스가 그 단추에 남는다", async ({ page: p }) => {
  await send(p);
  const copy = button(p, "주소 복사");
  await copy.click();
  await expect(p.locator("span[role=status]")).not.toBeEmpty();
  await expect(copy).toBeFocused();
});
