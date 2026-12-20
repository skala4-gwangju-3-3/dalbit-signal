import { test, expect } from "@playwright/test";
const report = "/r/h3Nc8sYd1QeK6uWa";
test("알림은 제목과 목록을 밀지 않고 키보드와 바깥 클릭으로 닫힌다", async ({
  page,
}) => {
  for (const role of ["duty", "merchant"]) {
    await page.goto(`/m?mock=${role}`);
    const trigger = page.locator(".notifications summary");
    const panel = page.locator(".notice-panel");
    const heading = page.locator("h1");
    const list = page.locator(".inbox");
    await expect(list.locator("article").first()).toBeVisible();
    await expect(trigger).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    const before = await Promise.all([
      heading.boundingBox(),
      list.boundingBox(),
    ]);
    await trigger.click();
    await expect(panel).toBeVisible();
    expect(
      await Promise.all([heading.boundingBox(), list.boundingBox()]),
    ).toEqual(before);
    const a = (await trigger.boundingBox())!;
    const b = (await panel.boundingBox())!;
    expect(b.y - a.y - a.height).toBe(6);
    expect(b.x + b.width).toBe(a.x + a.width);
    await page.keyboard.press("Tab");
    await expect(panel.getByRole("button").first()).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(trigger).toBeFocused();
    await trigger.press("Enter");
    await expect(panel).toBeVisible();
    await heading.click();
    await expect(panel).toBeHidden();
  }
});
test("운영 지표: 비율과 집계 건수, 유형별 막대와 숫자 열", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 720 });
  await page.goto("/ops?area=all");
  const processed = page.locator(".ratio").filter({ hasText: "처리율" });
  const replied = page.locator(".ratio").filter({ hasText: "24시간 안 회신" });
  await expect(processed.locator("b")).toHaveText("94%");
  await expect(processed).toContainText("122건 중 115건");
  await expect(replied.locator("b")).toHaveText("92%");
  await expect(replied).toContainText("120건 중 110건");

  const bars = page.locator(".categories");
  await expect(bars.locator("svg")).toHaveCount(7);
  await page.evaluate(() => document.fonts.ready);
  const rows = await bars.locator(":scope > div").evaluateAll((items) =>
    items.map((item) => {
      const number = item.querySelector("b")!;
      const range = document.createRange();
      range.selectNodeContents(number);
      const track = item.querySelector("svg")!.getBoundingClientRect();
      return {
        right: range.getBoundingClientRect().right,
        width: number.getBoundingClientRect().width,
        track: track.width,
        digits: getComputedStyle(number).fontVariantNumeric,
      };
    }),
  );
  for (const row of rows) {
    expect(Math.abs(row.right - rows[0].right)).toBeLessThan(1);
    expect(row.width).toBe(rows[0].width);
    expect(row.track).toBe(rows[0].track);
    expect(row.digits).toBe("tabular-nums");
  }

  await page.getByRole("checkbox", { name: /가상 민원/ }).uncheck();
  for (const card of [processed, replied]) {
    await expect(card.locator("b")).toHaveText("—");
    await expect(card).toContainText("집계 대상 없음");
  }
});
test("최근 7일 리포트: 스위치, 숫자 대조, 지자체와 오류", async ({
  page: p,
}) => {
  const trigger = p.getByRole("button", { name: "최근 7일 리포트" });
  const dialog = p.getByRole("dialog");
  const path = "/api/v1/metrics/report";
  const calls: URL[] = [];
  p.on("request", (r) => {
    const url = new URL(r.url());
    if (url.pathname === path) calls.push(url);
  });
  await p.goto("/ops");
  await expect(p.locator(".zone").first()).toBeVisible();
  await expect(trigger).toHaveCount(0);
  expect(calls).toHaveLength(0);
  for (const [width, height, scenario] of [
    [1440, 789, "enabled"],
    [1280, 720, "unchecked"],
  ] as const) {
    await p.setViewportSize({ width, height });
    await p.goto("/ops?mock=" + scenario);
    await trigger.click();
    expect(Object.fromEntries(calls.at(-1)!.searchParams)).toEqual({
      from: "2026-12-12",
      to: "2026-12-18",
    });
    const table = dialog.getByRole("table");
    await expect(table.locator(".ratio-value b")).toHaveText(["94%", "92%"]);
    for (const value of ["124건", "122건 중 115건", "120건 중 110건"])
      await expect(table).toContainText(value);
    const checked = scenario === "enabled";
    for (const text of ["요약", "민원 124건을 접수했습니다."])
      await expect(dialog.getByText(text)).toHaveCount(checked ? 1 : 0);
    expect(await p.evaluate(() => document.documentElement.scrollHeight)).toBe(
      height,
    );
    await p.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
    if (!checked)
      await expect(
        p.getByRole("button", { name: /^지자체 이관 [\d,]+$/ }),
      ).toHaveAttribute("aria-pressed", "true");
    await p.evaluate(() =>
      localStorage.setItem("dalbit.mock.role", JSON.stringify("gu")),
    );
  }
  for (const status of [404, 500]) {
    const response = p.waitForResponse(
      (r) => new URL(r.url()).pathname === path,
    );
    await p.goto(
      "/ops?mock=" + (status === 404 ? "report_404" : "report_error"),
    );
    expect((await response).status()).toBe(status);
    await expect(p.locator(".zone").first()).toBeVisible();
    await expect(trigger).toHaveCount(0);
  }
});
test("권한과 꺼진 기능", async ({ page: p }) => {
  for (const path of [
    "/ops?mock=merchant",
    "/ops/system?mock=duty",
    "/ops/print/qr?mock=gu",
    "/m?mock=gu",
  ]) {
    await p.goto(path);
    await expect(p.locator("main")).toContainText(
      "이 화면을 볼 권한이 없습니다",
    );
    await expect(p.getByText("시험 자료 초기화")).toHaveCount(0);
  }
  await p.goto("/ops/signal?mock=disabled");
  await expect(p.locator(".cell").first()).toBeVisible();
  await expect(p.getByText("가정 바꿔 보기")).toHaveCount(0);
});
test("접수 중단, 느린 응답, 500 오류와 글 복구", async ({ page: p }) => {
  await p.goto(report + "?mock=closed");
  await expect(p.locator("main")).toContainText(
    "지금은 이 구역에서 민원을 받지 않습니다",
  );
  await p.goto(report + "?mock=slow");
  await expect(p.getByText("불러오는 중")).toBeVisible();
  await p.locator("textarea").fill("지나갈 수가 없어요");
  await p.goto(report + "?mock=error_send");
  await expect(p.locator("textarea")).toHaveValue("지나갈 수가 없어요");
  await p.getByText("보내기", { exact: true }).click();
  await expect(p.getByText(/문의 번호/)).toBeVisible();
  await expect(p.locator("textarea")).toHaveValue("지나갈 수가 없어요");
});
test("가게 가정값은 완료 불가", async ({ page: p }) => {
  await p.goto("/m?mock=merchant");
  await p.getByText("노랑 신호일 때 미리 보기").click();
  await expect(p.getByText("가정값")).toBeVisible();
  await expect(p.getByText("확인했어요")).toBeDisabled();
  await p.getByRole("button", { name: "미리 보기 끄기" }).click();
  await expect(p.getByText("가정값")).toHaveCount(0);
});
test("기본 문안·회신 거절·직접 가리기·진행 안내", async ({ page: p }) => {
  await p.goto("/m?mock=ai_fallback");
  await p.locator("article .record").first().click();
  const approve = p.getByRole("button", { name: "회신 승인", exact: true });
  await expect(approve).toBeDisabled();
  await expect(approve).toHaveAccessibleDescription(
    "조치가 끝나면 승인할 수 있습니다",
  );
  await p.getByText("개인정보 가리기", { exact: true }).click();
  const mask = p.getByRole("dialog").locator("textarea");
  await mask.selectText();
  await p.getByText("저장", { exact: true }).click();
  await expect(p.locator(".excerpt")).toHaveText("[가림]");
  await p.getByText("초안 만들기").click();
  await expect(p.getByText("기본 문안")).toBeVisible();
  const text = await p.getByLabel("회신 글").inputValue();
  const progress = async () => {
    await p.getByText("진행 안내 보내기", { exact: true }).click();
    await p.getByRole("dialog").getByText("진행 안내 보내기").click();
    await expect(p.getByRole("dialog")).toHaveCount(0);
  };
  await p.evaluate(() => {
    const url = new URL(location.href);
    url.searchParams.set("mock", "rejected");
    history.replaceState(null, "", url);
  });
  await progress();
  await expect(p.locator(".problem")).toContainText("전화번호");
  await expect(p.getByLabel("회신 글")).toHaveValue(text);
  await p.evaluate(() => {
    const url = new URL(location.href);
    url.searchParams.set("mock", "default");
    history.replaceState(null, "", url);
  });
  await progress();
  await expect(p.locator(".reply")).toHaveText(text);
});
test("오늘 예보가 비었을 때만 실시간 신호로 안내", async ({ page: p }) => {
  await p.goto("/ops/signal?mock=empty");
  const live = p.getByRole("button", { name: "실시간 신호 보기" });
  const date = p.getByLabel("날짜");
  await expect(
    p.getByRole("button", { name: "지금", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(p.getByText("신호 자료가 없습니다")).toBeVisible();
  await expect(live).toHaveCount(0);
  await p.getByRole("button", { name: "15시 예보" }).click();
  await expect(p.getByText(/오늘 15시 예보는 15:00.*‘지금’ 탭/)).toBeVisible();
  const today = await date.inputValue();
  await date.fill("2026-12-17");
  await expect(p.getByText("신호 자료가 없습니다")).toBeVisible();
  await expect(live).toHaveCount(0);
  await date.fill(today);
  await expect(live).toBeVisible();
  await p.evaluate(() => {
    const url = new URL(location.href);
    url.searchParams.set("mock", "default");
    history.replaceState(null, "", url);
  });
  await live.click();
  await expect(
    p.getByRole("button", { name: "지금", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(p.locator(".basis .sensor-note")).toHaveAttribute(
    "title",
    /^.+ · \d+m · 평균 [\d.]+dB/,
  );
  await expect(live).toHaveCount(0);
});
test("신호 지연, 재생, 예보 비교", async ({ page: p }) => {
  await p.goto("/ops/signal?mock=stale");
  await expect(p.getByText("직전 수집분 사용", { exact: true })).toBeVisible();
  await p.goto("/ops/signal?mock=replay");
  await expect(p.getByText("재생 자료")).toBeVisible();
  await p.getByText("예보 대 실제").click();
  const matched = p.locator(".compare .summary-strip > div").filter({
    has: p.getByText("맞음", { exact: true }),
  });
  await expect(matched).toBeVisible();
  await expect(matched.locator("dd")).toHaveText(/^2칸\s*3칸 중$/);
  await expect(matched.getByText("3칸 중", { exact: true })).toBeVisible();
});
test("화면 아래쪽 선택칸은 위로 열고, 글자 검색·창 크기 변경을 지원한다", async ({
  page: p,
}) => {
  await p.setViewportSize({ width: 390, height: 640 });
  await p.emulateMedia({ reducedMotion: "reduce" });
  await p.goto(report);
  const trigger = p.getByRole("combobox", { name: "언어" });
  await trigger.evaluate((el) =>
    Object.assign(el.style, {
      position: "fixed",
      bottom: "20px",
      right: "16px",
      zIndex: 5,
    }),
  );
  await trigger.click();
  const list = p.getByRole("listbox");
  await expect(list).toHaveCSS("animation-name", "none");
  const anchor = (await trigger.boundingBox())!;
  const menu = (await list.boundingBox())!;
  expect(Math.abs(anchor.y - menu.y - menu.height - 6)).toBeLessThanOrEqual(1);
  await trigger.press("e");
  await trigger.press("Enter");
  await expect(p.getByRole("heading")).toHaveText("What happened?");
  await expect(trigger).toBeFocused();
  await trigger.click();
  await p.setViewportSize({ width: 360, height: 640 });
  await expect(list).toBeHidden();
});

test("민원인 언어와 요청 lang", async ({ page: p }) => {
  await p.goto(report);
  const hint = p.locator(".hint-sentence");
  await expect(hint).toHaveText([
    "이름·연락처는 쓰지 않아도 됩니다.",
    "전화번호 등은 자동으로 가립니다.",
    "상생지원단이 이름을 발견하면 직접 가립니다.",
  ]);
  for (const [code, title, ...sentences] of [
    [
      "ja",
      "何がありましたか？",
      /氏名.*連絡先/,
      /電話番号.*自動/,
      /氏名.*共生支援団/,
    ],
    [
      "zh",
      "发生了什么事？",
      /姓名.*联系方式/,
      /自动.*电话号码/,
      /共生支援团.*姓名/,
    ],
    [
      "en",
      "What happened?",
      /name.*contact details/,
      /automatically.*phone numbers/,
      /Coexistence Support Team.*names/,
    ],
  ] as const) {
    await p.getByRole("combobox").click();
    await p.locator(`[role=option][data-value=${code}]`).click();
    await expect(p.getByRole("heading")).toHaveText(title);
    await expect(p.locator("html")).toHaveAttribute("lang", code);
    await expect(hint).toHaveText(sentences);
  }
  await p.locator("textarea").fill("Too loud");
  const post = p.waitForRequest((r) => r.url().endsWith("/public/reports"));
  await p.getByText("Send", { exact: true }).click();
  expect((await post).postDataJSON().lang).toBe("en");
  await p.getByText("View my report").click();
  await expect(p.getByText("Reply deadline")).toBeVisible();
});
test("서랍 중간에 취소하고 다시 열기", async ({ page: p }) => {
  await p.goto("/ops");
  const row = p.locator("article .record").first();
  for (let n = 0; n < 3; n++) {
    await row.click();
    await expect(p.getByRole("dialog")).toBeVisible();
    await p.keyboard.press("Escape");
    await expect(p.getByRole("dialog")).toHaveCount(0);
    await expect(row).toBeFocused();
  }
  await row.click();
  await expect(p.getByRole("dialog")).toContainText("민원 상세");
});
test("구역 목록 필터와 지자체 읽기 전용", async ({ page: p }) => {
  await p.goto("/ops?mock=gu");
  await expect(
    p.getByRole("button", { name: /^지자체 이관 [\d,]+$/ }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(
    p.getByText("지도 대신 구역 목록을 보여 드립니다."),
  ).toBeVisible();
  await p.locator(".zone").first().click();
  await expect(p.getByText("지자체 이관한 민원이 없습니다")).toBeVisible();
  await p.getByText("구역 선택 해제").click();
  await p.locator("article .record").first().click();
  await expect(p.getByRole("dialog")).toContainText("처리 기록");
  await expect(p.getByRole("dialog").getByRole("button")).toHaveCount(1);
});

test("B-10 외국어를 고른 시민에게 오류·대기·접수 중지 안내도 그 언어로 나온다", async ({ page: p }) => {
  await p.addInitScript(() => localStorage.setItem("dalbit.language", '"en"'));
  await p.goto(report + "?mock=error_send");
  await p.locator("textarea").fill("Too loud");
  await p.getByText("Send", { exact: true }).click();
  const problem = p.locator(".problem");
  await expect(problem).toContainText("The server has a temporary problem");
  await expect(problem).toContainText("Reference number");
  expect(await problem.innerText()).not.toMatch(/[가-힣]/);
  await p.goto(report + "?mock=closed");
  await expect(p.locator(".safety")).toContainText("Emergency? Call");
  await expect(p.locator("main")).not.toContainText("위급하면");
});

test("R2R-02 영어를 고른 시민이 보는 오류 화면의 '처음 화면' 링크도 영어다", async ({ page: p }) => {
  await p.addInitScript(() => localStorage.setItem("dalbit.language", JSON.stringify("en")));
  await p.goto("/s/SS2-K7QM?t=tok&mock=error");
  await expect(p.getByRole("alert")).toBeVisible();
  await expect(p.getByRole("link", { name: /Home/ })).toBeVisible();
  await expect(p.getByText("← 처음 화면")).toHaveCount(0);
});

test.describe("R2R-11 /about/data는 한국어 화면이라 오류 문구도 한국어다", () => {
  test.use({ locale: "en-US" });
  test("외국어 브라우저로 열어도 오류·대기 문구가 한국어다", async ({ page: p }) => {
    await p.goto("/about/data?mock=error");
    const alert = p.locator(".problem");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText("서버에 잠시 문제가 있어요");
    await expect(alert).not.toContainText("Try again");
  });
});
