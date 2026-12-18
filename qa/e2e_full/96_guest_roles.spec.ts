import { expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { asGuest, bar, checkScreen, guestPath, roles, test, type Role } from "./helpers_guest";

function card(page: Page, name: string) {
  const options = { name: new RegExp(`^${name}`) };
  return page.getByRole("button", options).or(page.getByRole("link", options));
}

async function chooser(page: Page) {
  for (const { name, guide } of Object.values(roles)) {
    await expect(card(page, name)).toBeVisible();
    await expect(page.getByText(guide)).toBeVisible();
  }
  await expect(card(page, "민원인")).toBeVisible();
  await expect(page.getByText("민원을 내고 처리 과정을 확인해요.")).toBeVisible();
  await checkScreen(page, "guest");
}

test("첫 화면에서 다섯 역할을 차례로 바꾼다", async ({ page, auth }) => {
  await page.goto("/");
  await checkScreen(page, "home");
  await page.getByRole("link", { name: /화면별로 둘러보기/ }).click();
  await expect(page).toHaveURL("/guest");
  await chooser(page);
  expect(auth).toEqual([]);
  for (const role of Object.keys(roles) as Role[]) {
    const { name, guide } = roles[role];
    await asGuest(page, role, () => card(page, name).click());
    await expect(page.getByText(guide).first()).toBeVisible();
    await expect(bar(page).getByText("직원 로그인", { exact: true })).toBeVisible();
    await expect(bar(page).getByText("나가기", { exact: true })).toBeVisible();
    await bar(page).getByText("역할 바꾸기", { exact: true }).click();
    await expect(page).toHaveURL("/guest");
    await expect(card(page, "민원인")).toBeVisible();
  }
  await card(page, "민원인").click();
  await expect(page).toHaveURL(/\/#howto$/);
  await expect(page.locator("#howto-video")).toBeVisible();
  expect(auth).toEqual(Object.keys(roles).map(() => guestPath));
});

test("잘못된 역할은 선택 화면, 연속 클릭은 인증 한 번, 나가기는 로그아웃 한 번", async ({ page, auth }) => {
  await page.goto("/guest?role=unknown");
  await chooser(page);
  expect(auth).toEqual([]);
  await asGuest(page, "ops", () => card(page, "운영").dblclick());
  await bar(page).getByRole("button", { name: "나가기" }).click();
  await expect(page).toHaveURL("/");
  expect(auth).toEqual([guestPath, "/api/v1/auth/logout"]);
  expect((await page.context().cookies()).some((c) => c.name === "dalbit_session")).toBe(false);
});

test("QR 인쇄 주소는 설명과 예시만 제공한다", async ({ page, auth }) => {
  await asGuest(page, "ops", () => page.goto("/guest?role=ops"));
  await page.goto("/ops/print/qr");
  await expect(page.getByText("구역마다 붙이는 민원용 QR을 인쇄하는 화면이에요")).toBeVisible();
  await expect(page.locator("main").getByRole("img")).toHaveCount(1);
  await expect(page.locator("canvas")).toHaveCount(0);
  await checkScreen(page, "ops-qr");
  expect(auth).toEqual([guestPath]);
});

for (const role of Object.keys(roles) as Role[]) {
  test(`${roles[role].name} · ${roles[role].home} 쿠키 삭제 뒤 새로고침하면 로그인 화면과 둘러보기 링크`, async ({ page, auth }) => {
    await asGuest(page, role, () => page.goto(`/guest?role=${role}`));
    expect((await page.context().cookies()).some((c) => c.name === "dalbit_session")).toBe(true);
    await page.context().clearCookies();
    await page.reload();
    // 직원 화면의 기존 흐름: 세션이 없으면 로그인으로 가고, 거기서 역할 고르기로 다시 들어간다.
    await expect(page).toHaveURL(/\/login\?next=/);
    await expect(page.getByRole("link", { name: /화면별로 둘러보기/ })).toHaveAttribute("href", "/guest");
    expect(auth).toEqual([guestPath]);
  });
}

// /try는 실제로 연습 기록을 저장한다. 화면 전이만 계약 예시로 검증하고
// sandbox POST는 브라우저 네트워크에 넘기지 않는다. 다른 요청은 공통 감시 대상이다.
async function sandboxUI(page: Page) {
  const fixture = (name: string) => JSON.parse(readFileSync(join(__dirname, "../../contracts/mock", `${name}.json`), "utf8"));
  return page.evaluateHandle(({ start, end }) => {
    const original = window.fetch.bind(window);
    const path = "/api/v1/demo/sandbox";
    const calls: string[] = [];
    const steps: Record<string, string> = { start: "reported", ack: "acked", resolve: "resolved", draft: "drafted", approve: "replied" };
    window.fetch = async (input, init) => {
      const req = input instanceof Request ? input : new Request(input, init);
      const url = new URL(req.url);
      if (req.method !== "POST" || url.origin !== location.origin ||
          (url.pathname !== path && url.pathname !== `${path}/${start.sid}/step`))
        return original(input, init);
      const body = await req.json();
      const first = url.pathname === path;
      const action = first ? "start" : body.action;
      calls.push(action);
      if (first ? !body.text : req.headers.get("X-Sandbox-Token") !== start.sandbox_token)
        throw Error("체험 요청 형식 오류");
      const step = steps[action];
      if (step === "replied") {
        end.report.reply.text = body.reply_text;
        window.fetch = original;
        return Response.json(end);
      }
      return Response.json({ ...start, step, draft: step === "drafted" ? end.draft : null });
    };
    return calls;
  }, { start: fixture("sandbox_start"), end: fixture("sandbox_replied") });
}

// 3분 체험(/try)이 없어져 이 단계 시험은 건너뛴다(사용법 영상으로 대체).
for (const role of [] as ("resident" | "gu" | "ops")[]) {
  const goal = role === "resident" ? "/try 완주" : `회신 → ${roles[role].name} 화면 보기`;
  test(`주민 4단계(계약 예시) · ${goal}`, async ({ page, auth }) => {
    await page.goto("/try");
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    await button("예시 문장 넣기").click();
    const calls = await sandboxUI(page);
    for (const [stage, actions] of [
      ["민원 접수", ["보내기"]],
      ["가게 열람·조치", ["열람 확인", "조치 완료"]],
      ["상생지원단 회신 승인", ["초안 만들기", "회신 승인"]],
      ["민원인이 회신 받음", []],
    ] as const) {
      await expect(page.locator('.journey [aria-current="step"]')).toContainText(stage);
      if (role === "resident") await checkScreen(page, `try-${stage}`);
      for (const name of actions) await button(name).click();
    }
    expect(await calls.jsonValue()).toEqual(["start", "ack", "resolve", "draft", "approve"]);
    await expect(button("다시 체험")).toBeVisible();
    await expect(page.locator(".excerpt")).not.toBeEmpty();
    expect(auth).toEqual([]);
    if (role === "resident") return;
    await expect(page.getByText("24시간 안에 회신하지 못하면 지자체 이관 목록에 올라가요.")).toBeVisible();
    await expect(page.getByText("상권 전체 신호는 운영 화면에서 봐요.")).toBeVisible();
    const link = page.getByRole("link", { name: new RegExp(`${roles[role].name} 화면 보기`) });
    await expect(link).toHaveAttribute("href", `/guest?role=${role}`);
    await asGuest(page, role, () => link.click());
    expect(auth).toEqual([guestPath]);
  });
}
