import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { S } from "../src/lib/labels";
import { span, week } from "../src/lib/duty";

function fixture<T>(name: string): T {
  return JSON.parse(
    readFileSync(
      resolve(__dirname, `../../contracts/mock/${name}.json`),
      "utf8",
    ),
  );
}
const report = fixture<S["ReportDetail"]>("report_detail");
const user = fixture<S["Me"]>("me_duty");
const now = user.server_time;
const people = ["김상생", "박상생"].map((display_name, i) => ({
  display_name,
  user_id: i ? "10000000-0000-4000-8000-000000000002" : user.user_id,
  push_devices: i ? 0 : 1,
  area_ids: user.area_ids,
}));
const area_id = user.area_ids[0];
const current: S["RosterShift"] = {
  ...span("2026-12-18", "18:00", "22:00"),
  id: 1,
  area_id,
  user_name: "김상생",
  user_id: user.user_id,
  backup_user_name: "박상생",
  backup_user_id: people[1].user_id,
};
const gap = span("2026-12-19", "02:00", "06:00");
const target = week(now, 3);
const endpoint = "https://fcm.googleapis.com/fcm/send/mock-browser-only";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

// All requests terminate here, even on a deployed build. Never use a staff session,
// a real push service, or a real roster. Only the third future week accepts mock PUTs.
// 직원 머리줄 알림은 누르면 열리는 팝오버(details.push-pop)다. 안의 단추를 보기 전에 연다.
async function openPush(page: Page) {
  const pop = page.locator("details.push-pop");
  await expect(pop).toBeVisible();
  if (!(await pop.evaluate((d) => (d as HTMLDetailsElement).open))) await pop.locator("summary").click();
}
async function intercept(page: Page, role: S["Role"] = "ops", denied = false) {
  const context = page.context();
  await context.grantPermissions(["notifications"]);
  await context.addInitScript((denied) => {
    // Headless Chromium can report a denied OS surface despite the browser grant.
    // Keep requestPermission and the Permissions API real; simulate the OS surface.
    Object.defineProperty(Notification, "permission", {
      configurable: true,
      value: denied ? "denied" : "default",
    });
    const original = window.fetch;
    window.fetch = (input, init) => {
      if (
        input instanceof Request &&
        new URL(input.url).pathname.startsWith("/api/")
      )
        input.headers.set("Accept", "msw/passthrough");
      return original(input, init);
    };
    const workers = navigator.serviceWorker;
    const register = workers.register.bind(workers);
    workers.register = async (url, options) => {
      if (String(url) === "/sw.js") {
        sessionStorage.setItem("registered", options?.scope ?? "");
        // Browser MSW already owns scope / in the mock build.
        const existing = await workers.getRegistration("/");
        if (existing?.active?.scriptURL.endsWith("/mockServiceWorker.js"))
          return existing;
      }
      return register(url, options);
    };
    const sub = {
      endpoint: "https://fcm.googleapis.com/fcm/send/mock-browser-only",
      toJSON: () => ({ keys: { p256dh: "test-public", auth: "test-auth" } }),
      unsubscribe: async () => {
        localStorage.removeItem("testDevice");
        sessionStorage.setItem("unsubscribed", "yes");
        return true;
      },
    };
    Object.assign(PushManager.prototype, {
      getSubscription: async () =>
        localStorage.getItem("testDevice") ? sub : null,
      subscribe: async (options: PushSubscriptionOptionsInit) => {
        if (
          !options.userVisibleOnly ||
          !(options.applicationServerKey instanceof Uint8Array)
        )
          throw Error("push options");
        localStorage.setItem("testDevice", "on");
        return sub;
      },
    });
    Object.defineProperty(navigator, "share", {
      configurable: true,
      value: undefined,
    });
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (text: string) => sessionStorage.setItem("copy", text),
      },
    });
  }, denied);
  const writes: { path: string; method: string; body: unknown }[] = [];
  const read = new Set<number>();
  const state = {
    role,
    writes,
    enabled: true,
    onDuty: "primary",
    handover: false,
    reject: false,
    nextMondayBusy: false,
    refreshes: 0,
    shifts: [] as S["DutyRosterPut"]["shifts"],
  };
  await context.route("**/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = req.method();
    const json = (value: unknown, status = 200) =>
      route.fulfill({ json: value, status });
    const empty = () => route.fulfill({ status: 204 });
    if (method !== "GET") {
      if (!path.startsWith("/public/"))
        expect(req.headers()["x-requested-with"]).toBe("dalbit-web");
      writes.push({
        method,
        path: path + url.search,
        body: req.postDataJSON(),
      });
    }
    if (path === "/me") {
      const me = fixture<S["Me"]>(
        state.role === "gu" ? "me_ops" : `me_${state.role}`,
      );
      return json({
        ...me,
        role: state.role,
        features: { ...me.features, map: false, report_narrative: false },
      });
    }
    if (path === "/public/data-sources") {
      const data = fixture<S["DataSourceList"]>("data_sources");
      const permits = data.sources.find((x) => x.id === "permits")!;
      permits.name = "일반음식점 인허가 정보(성동·광진·동작·관악·서초·강남·도봉·노원구)";
      permits.dataset_id = "OA-18655, OA-18656 외 LOCALDATA_072404 구별 6종";
      data.sources.find((x) => x.id === "places")!.use =
        "운영 상권 5곳 경계(성수카페거리·건대입구역·사당역·가로수길·창동 신경제 중심지)";
      data.ai_services[0].name = "Jev jev-1.14.0 (TypeSafe)";
      data.ai_services[1].name = "gpt-6-luna (OpenAI)";
      return json(data);
    }
    if (path === "/public/push/config")
      return json({
        enabled: state.enabled,
        vapid_public_key: state.enabled ? "BAEE" : null,
      });
    if (
      path === "/push/subscriptions" ||
      path.endsWith("/push") ||
      path === "/auth/logout"
    )
      return empty();
    if (path === "/push/test") return json({ devices: 1, sent: 1 });
    if (path === "/duty/now") {
      state.refreshes++;
      const swapped = state.handover && state.refreshes > 1;
      const next = {
        ...current,
        id: 2,
        ...span("2026-12-18", "22:00", "02:00"),
        ...(state.handover && {
          user_name: people[1].display_name,
          user_id: people[1].user_id,
          backup_user_name: null,
          backup_user_id: null,
        }),
      };
      return json({
        server_time: swapped
          ? next.starts_at
          : state.handover ? "2026-12-18T21:59:59+09:00" : now,
        items: [
          {
            area_id,
            area_name: "성수카페거리",
            me_on_duty: state.onDuty,
            roster_used: true,
            current: swapped ? next : current,
            gaps: [gap],
            next: swapped ? null : next,
          },
        ],
      });
    }
    if (path === "/duty/roster") {
      const range =
        method === "PUT"
          ? (req.postDataJSON() as S["DutyRosterPut"])
          : Object.fromEntries(url.searchParams);
      if (method === "PUT") {
        expect(range).toMatchObject({
          area_id,
          from: target.from,
          to: target.to,
        });
        if (state.reject)
          return json(
            { message: "근무 시간이 겹쳐요. 시간을 바꿔 주세요." },
            422,
          );
        state.shifts = req.postDataJSON().shifts;
      }
      const items =
        range.from === week(now).from
          ? [current]
          : range.from !== target.from
            ? []
            : state.shifts.map((s, i) => ({
                ...s,
                id: i + 10,
                area_id,
                user_name: "김상생",
                backup_user_name: s.backup_user_id ? "박상생" : null,
              }));
      if (state.nextMondayBusy && range.from === target.from && range.to !== target.to)
        items.push({
          ...current,
          ...span(week(now, 4).dates[0], "01:00", "06:00"),
        });
      return json({
        area_id,
        from: range.from,
        to: range.to,
        people,
        items,
        server_time: now,
      });
    }
    if (path === "/ops/brief")
      return json({
        text: `${url.searchParams.get("area_id")} 민원 2건`,
        url: "/ops",
        generated_at: now,
      });
    if (path === "/notifications") {
      const items = ["new_report", "shift_start", "handover", "duty_gap"].map(
        (kind, id) => ({
          id,
          kind,
          report_id: id ? null : report.id,
          area_id,
          public_code: id ? null : report.public_code,
          zone_name: id ? null : report.zone_name,
          created_at: now,
          starts_at: id === 3 ? gap.starts_at : null,
          count: id === 2 ? 3 : null,
          read_at: read.has(id) ? now : null,
        }),
      );
      return json({
        items,
        unread: items.length - read.size,
        server_time: now,
      });
    }
    if (path.endsWith("/read")) {
      read.add(Number(path.split("/")[2]));
      return empty();
    }
    if (path.startsWith("/reports/"))
      return path === `/reports/${report.id}` ? json(report) : json({}, 404);
    if (path.startsWith("/public/reports/"))
      return json(fixture("public_report_received"));
    const files: Record<string, string> = {
      "/public/config": "public_config",
      "/reports": "reports_list",
      "/areas": "areas",
      "/api/health": "health",
      "/metrics/summary": "metrics_summary",
      "/actions": "actions_empty",
      "/public/signal": "public_signal",
      "/signals": "signals_board",
    };
    if (files[path]) return json(fixture(files[path]));
    return json({}, 404);
  });
  return state;
}

async function widths(page: Page) {
  const { measureLines } = await import(
    resolve(__dirname, "../scripts/measure-lines.mjs")
  );
  for (const width of [360, 390, 768, 1024, 1366, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.evaluate(async () => {
      await document.fonts.ready;
      await new Promise(requestAnimationFrame);
    });
    if (process.env.P10_SHOTS)
      await page.screenshot({
        path: test
          .info()
          .outputPath(`${width}-${await page.locator("dialog").count()}.png`),
        fullPage: true,
      });
    const lines = (await page.evaluate(measureLines)) as { issues: unknown[] };
    expect.soft(lines.issues, `줄바꿈 ${width}px`).toEqual([]);
    expect(
      await page.evaluate(() => {
        const nodes = document.querySelectorAll(
          ".push-control, .nav, .week-grid, .shift, .duty-strip, .notice-panel, .shift-form, .toolbar",
        );
        return [document.documentElement, ...nodes]
          .filter((el) => {
            const box = el.getBoundingClientRect();
            return (
              box.width &&
              (el.scrollWidth > el.clientWidth + 1 ||
                box.left < -1 ||
                box.right > innerWidth + 1)
            );
          })
          .map((el) => el.className || "html");
      }),
      `${width}px`,
    ).toEqual([]);
  }
}

export function p10Tests() {
  test("P10 직원 알림 등록·시험·끄기·로그아웃 순서", async ({ page }) => {
    const state = await intercept(page, "merchant");
    await page.goto("/m");
    await openPush(page);
    const on = button(page, "알림 켜기");
    await expect(on).toBeVisible();
    expect(
      await page.evaluate(() => sessionStorage.getItem("registered")),
    ).toBeNull();
    await on.click();
    await expect(page.getByText("알림 켜짐", { exact: true })).toBeVisible();
    expect(
      await page.evaluate(() => sessionStorage.getItem("registered")),
    ).toBe("/");
    await widths(page);
    await page.reload();
    await openPush(page);
    await button(page, "시험 알림").click();
    await expect(page.getByText(/1대에 보냈어요/)).toBeVisible();
    await button(page, "끄기").click();
    await on.click();
    await expect(button(page, "시험 알림")).toBeVisible();
    await page.evaluate(() => sessionStorage.removeItem("unsubscribed"));
    await button(page, "로그아웃").click();
    await expect(page).toHaveURL(/\/login$/);
    expect(
      await page.evaluate(() => sessionStorage.getItem("unsubscribed")),
    ).toBe("yes");
    expect(state.writes.map((w) => w.method + " " + w.path)).toEqual([
      "POST /push/subscriptions",
      "POST /push/test",
      "DELETE /push/subscriptions",
      "POST /push/subscriptions",
      "DELETE /push/subscriptions",
      "POST /auth/logout",
    ]);
    expect(state.writes[4].body).toEqual({ endpoint });
  });

  test("P10 민원인 화면(QR 접수·접수증·내 민원)은 알림 권한을 묻지 않고 알림 체크가 없다", async ({ page }) => {
    await page.addInitScript(() => {
      const w = window as unknown as { asked: number };
      w.asked = 0;
      Notification.requestPermission = () => {
        w.asked++;
        return Promise.resolve("denied");
      };
    });
    const asked = () =>
      page.evaluate(() => (window as unknown as { asked: number }).asked);
    const gone = async () => {
      await expect(page.getByText(/알림 받기|이 폰으로 알림|알림 허용|폰 알림/)).toHaveCount(0);
      await expect(page.locator(".notify-check, .notify-note, .push-control")).toHaveCount(0);
    };
    await page.goto("/r/h3Nc8sYd1QeK6uWa");
    await page.getByRole("textbox").fill("가게 앞에 쓰레기가 쌓였어요.");
    await gone();
    await button(page, "보내기").click();
    await expect(page.locator(".receipt-code")).toContainText("SS2-K7QM");
    await expect(page.getByRole("heading", { name: "회신은 내 민원 화면으로 받아요" })).toBeVisible();
    await gone();
    await page.getByRole("link", { name: "내 민원 보기" }).click();
    await expect(page.locator(".steps")).toBeVisible();
    await gone();
    expect(await asked()).toBe(0);
    await page.goto("/s/SS2-K7QM?t=local-test");
    await gone();
    expect(await asked()).toBe(0);
  });

  test("P10 QR 접수 이메일 형식이 틀리면 브라우저 말풍선 대신 앱 문구가 뜬다", async ({ page }) => {
    for (const [lang, bad, text] of [
      ["ko", "이메일 주소를 다시 확인해 주세요", ""],
      ["en", "Please check your email address", ""],
      ["zh", "请重新确认邮箱地址", ""],
      ["ja", "メールアドレスをもう一度確認してください", ""],
    ]) {
      void text;
      await page.goto("/r/h3Nc8sYd1QeK6uWa?mock=mail");
      await page.evaluate((l) => localStorage.setItem("dalbit.language", JSON.stringify(l)), lang);
      await page.goto("/r/h3Nc8sYd1QeK6uWa?mock=mail");
      await page.getByRole("textbox").first().fill("가게 앞에 쓰레기가 쌓였어요.");
      await page.locator('input[inputmode="email"]').fill("abc@");
      await page.locator("form button[type=submit]").click();
      await expect(page.getByText(bad)).toBeVisible();
      expect(
        await page.locator("form").evaluate((f) => (f as HTMLFormElement).noValidate),
      ).toBe(true);
    }
  });

  test("접수 중단 화면에는 처음 화면으로 가는 링크가 4개 언어로 있다", async ({ page }) => {
    for (const [lang, link] of [
      ["ko", "처음 화면으로"],
      ["en", "Back to the start page"],
      ["zh", "返回首页"],
      ["ja", "最初の画面へ"],
    ]) {
      await page.goto("/r/h3Nc8sYd1QeK6uWa?mock=closed");
      await page.evaluate((l) => localStorage.setItem("dalbit.language", JSON.stringify(l)), lang);
      await page.goto("/r/h3Nc8sYd1QeK6uWa?mock=closed");
      const a = page.getByRole("link", { name: link });
      await expect(a).toBeVisible();
      await expect(a).toHaveAttribute("href", "/");
    }
  });

  test("P10 직원 지원 안 함·거부·아이폰·서버 끔", async ({ page }) => {
    const state = await intercept(page, "gu");
    await page.goto("/ops");
    await openPush(page);
    await expect(button(page, "알림 켜기")).toBeVisible();
    await page.evaluate(() => {
      Object.defineProperty(Notification, "permission", { value: "denied" });
      dispatchEvent(new Event("focus"));
    });
    await expect(page.locator(".nav .push-control").getByText(/알림이 꺼졌어요/)).toBeVisible();
    await page.evaluate(() => {
      Object.defineProperty(window, "PushManager", { value: undefined });
      dispatchEvent(new Event("focus"));
    });
    await expect(page.getByText(/알림을 지원하지 않아요/)).toBeVisible();
    await page.evaluate(() => {
      Object.defineProperty(navigator, "userAgent", { value: "iPhone Safari" });
      dispatchEvent(new Event("focus"));
    });
    await expect(page.getByText(/공유 → 홈 화면에 추가/)).toBeVisible();
    state.enabled = false;
    const config = page.waitForResponse(/push\/config/);
    await page.reload();
    await config;
    await expect(page.locator(".push-control")).toHaveCount(0);
  });

  test("P12 줄 경계 검사: 구분점과 코드, 숫자만 갈라진 경우", async ({ page }) => {
    const { measureLines } = await import(resolve(__dirname, "../scripts/measure-lines.mjs"));
    await page.setContent(`
      <style>
        p { width: 4ch; font: 16px monospace; word-break: break-all }
        div { display: flex; flex-wrap: wrap; width: 50px }
        div span { flex: none; width: 40px }
        div span + span::before { content: "·" }
      </style>
      <p>abc· abc</p><p>abc ·abc</p><div><span>A</span><span>B</span></div>
      <p>OA-<span>18655</span></p><p>LOCALDATA_072404</p><p>15084084</p>
      <p>1508<br>4084</p><p>1508 4084</p><p>A·B</p>
    `);
    const { issues } = await page.evaluate(measureLines) as { issues: { kind: string }[] };
    expect(issues.map((issue) => issue.kind).sort()).toEqual(["g", "g", "g", "h", "h", "h", "h"]);
  });

  test("P12 긴 제공처의 자료 번호와 AI 원표기", async ({ page }) => {
    await intercept(page);
    await page.goto("/about/data");
    await expect(page.locator(".ai-service b")).toHaveText([
      "Jev 1.14.0 (TypeSafe)",
      "GPT-6 luna (OpenAI)",
    ]);
    await expect(page.getByRole("link", { name: "OA-18655" })).toHaveAttribute("href", /OA-18655/);
    await expect(page.getByRole("link", { name: "OA-18656" })).toHaveAttribute("href", /OA-18656/);
    await widths(page);
  });

  test("P12 차단 안내만 기기에 숨기고 알림함에서 권한을 확인한다", async ({ page }) => {
    const state = await intercept(page, "ops", true);
    await page.goto("/ops");
    await openPush(page);
    const close = button(page, "알림 안내 닫기");
    const panel = page.locator(".notice-panel");
    await expect(close).toBeVisible();
    await expect(page.locator(".duty-strip")).toContainText("다음 22:00");
    await expect(page.locator(".bars svg").first()).toBeVisible();
    await widths(page);
    for (const [width, height] of [[360, 640], [390, 844], [1366, 768], [1440, 900]]) {
      await page.setViewportSize({ width, height });
      const layout = await page.evaluate(() => {
        const sum = document.querySelector(".push-control summary")!.getBoundingClientRect();
        const pan = document.querySelector(".push-panel")!.getBoundingClientRect();
        return {
          sum: sum.height, row: sum.bottom, panelIn: pan.left >= 0 && pan.right <= innerWidth,
          height: document.documentElement.scrollHeight,
        };
      });
      expect(layout.sum).toBeLessThan(44);
      expect(layout.row).toBeLessThan(80); // 알림 단추는 머리줄 첫 줄에 있다
      expect(layout.panelIn).toBe(true);
      if (width >= 1366) expect(layout.height).toBe(height);
    }
    await close.click();
    await expect(close).toHaveCount(0);
    // 닫은 뒤에도 머리줄 알림 설정 단추는 남는다.
    await expect(page.locator("details.push-pop summary")).toBeVisible();
    await page.reload();
    await expect(page.locator("details.push-pop summary")).toBeVisible();
    await page.locator(".notifications summary").click();
    await expect(panel).toContainText("브라우저 설정에서 허용하세요");
    await expect(close).toHaveCount(0);
    state.role = "merchant";
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/m");
    await page.locator(".notifications summary").click();
    await expect(panel).toContainText("알림이 꺼졌어요");
    await expect(close).toHaveCount(0);
    await page.evaluate(() => {
      Object.defineProperty(Notification, "permission", { value: "granted" });
      dispatchEvent(new Event("focus"));
    });
    await openPush(page);
    await expect(button(page, "알림 켜기")).toBeVisible();
    await expect(panel).not.toContainText("알림이 꺼졌어요");
    expect(state.writes).toEqual([]);
  });

  test("P10 지자체 공유 취소는 오류나 복사 없이 끝난다", async ({ page }) => {
    await intercept(page, "gu");
    await page.goto("/ops?area=all");
    await page.evaluate(() =>
      Object.defineProperty(navigator, "share", {
        value: async ({ text }: ShareData) => {
          sessionStorage.setItem("share", text!);
          throw new DOMException("취소", "AbortError");
        },
      }),
    );
    await button(page, "현황 공유").click();
    await expect
      .poll(() => page.evaluate(() => sessionStorage.getItem("share")))
      .toMatch(/^all 민원 2건\n민원 전체 \d+건/);
    await expect(button(page, "현황 공유")).toBeEnabled();
    await expect(page.locator("[data-sonner-toast]")).toHaveCount(0);
    expect(
      await page.evaluate(() => sessionStorage.getItem("copy")),
    ).toBeNull();
  });

  test("P10 운영 알림함 읽음·상세·근무표 이동 및 현황 복사", async ({
    page,
  }) => {
    const state = await intercept(page);
    await page.goto("/ops");
    await openPush(page);
    await expect(button(page, "알림 켜기")).toBeVisible();
    // 팝오버는 아래 단추를 가리므로 확인 뒤 닫는다.
    await page.keyboard.press("Escape");
    await expect(page.locator("details.push-pop")).not.toHaveAttribute("open", "");
    await expect(page.getByText("지금 상생지원단 김상생")).toBeVisible();
    await expect(page.getByText("내일 02:00~06:00 상생지원단 없음")).toBeVisible();
    await page.setViewportSize({ width: 1440, height: 844 });
    await button(page, "현황 공유").click();
    await expect(
      page.getByText("복사했어요. 단톡방에 붙여 넣으세요"),
    ).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.getItem("copy"))).toMatch(
      new RegExp(`^${area_id} 민원 2건\\n민원 전체 \\d+건`),
    );
    const bell = page.locator(".notifications summary");
    await expect(bell).toContainText("알림 4건");
    await bell.click();
    const panel = page.locator(".notice-panel");
    await expect(panel).toContainText("넘겨받은 미처리 3건");
    await expect(panel).toContainText("곧 근무 시작");
    await widths(page);
    await panel.getByText("새 민원").click();
    await expect(page.locator("dialog .timeline")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(bell).toContainText("알림 3건");
    await bell.click();
    await panel.getByText(/상생지원단 빈 시간/).click();
    await expect(page).toHaveURL(`/ops/duty?area=${area_id}`);
    await expect(page.locator(".week-grid")).toBeVisible();
    expect(state.writes.map((w) => w.path)).toEqual([
      "/notifications/0/read",
      "/notifications/3/read",
    ]);
  });

  test("P10 민원 링크와 없는 민원·상생지원단·예비·다음 근무", async ({ page }) => {
    const state = await intercept(page);
    for (const path of ["/ops", "/m"]) {
      state.role = path === "/m" ? "duty" : "ops";
      await page.goto(`${path}?report=${report.id}`);
      await expect(page.locator(".timeline")).toBeVisible();
      await page.goto(`${path}?report=00000000-0000-4000-8000-000000000000`);
      await expect(page).toHaveURL(path);
      await expect(page.locator("article .record").first()).toBeVisible();
      await expect(page.locator("main .problem")).toHaveCount(0);
    }
    await expect(page.locator(".duty-strip")).toContainText(
      "지금 성수카페거리 상생지원단이에요",
    );
    state.onDuty = "backup";
    await page.reload();
    await expect(page.locator(".duty-strip")).toContainText("예비 상생지원단원이에요");
    state.onDuty = "none";
    await page.reload();
    await expect(page.locator(".duty-strip")).toContainText(
      "다음 근무 금 22:00",
    );
    await page.goto("/ops/duty");
    await expect(page.locator(".week-grid")).toBeVisible();
    await expect(button(page, "근무 추가")).toHaveCount(0);
    state.role = "gu";
    await page.reload();
    await expect(page.getByText(/보기 전용/)).toBeVisible();
    await expect(page.locator(".week-grid button")).toHaveCount(0);
  });

  test("P10 교대 시각에 새로고침 없이 다음 상생지원단을 표시한다", async ({ page }) => {
    const state = await intercept(page);
    state.handover = true;
    state.onDuty = "none";
    await page.goto("/ops");
    const strip = page.locator(".duty-strip");
    await expect(strip).toContainText("지금 상생지원단 김상생");
    await expect(strip).toContainText("다음 22:00 박상생");
    await expect(strip).toContainText("지금 상생지원단 박상생", { timeout: 5000 });
    await expect(strip).toContainText("02:00까지");
    expect(state.refreshes).toBeGreaterThan(1);
    expect(state.writes).toEqual([]);
  });

  test("P10 일요일 밤 근무가 다음 주 월요일 근무를 지우지 않는다", async ({ page }) => {
    const state = await intercept(page);
    state.nextMondayBusy = true;
    await page.goto("/ops/duty");
    for (let i = 0; i < 3; i++) await button(page, "다음 주").click();
    await page.locator(".day-column").last().getByRole("button").click();
    await button(page, "22~02").click();
    const dialog = page.getByRole("dialog");
    await dialog
      .getByRole("combobox", { name: "상생지원단", exact: true })
      .selectOption(user.user_id);
    await button(page, "저장").click();
    await expect(dialog.getByRole("alert")).toContainText("다음 주 근무와 겹쳐요");
    expect(state.writes).toEqual([]);
  });

  test("P10 3주 뒤의 근무 추가·422·자정 넘김·수정·삭제·원복", async ({
    page,
  }) => {
    const state = await intercept(page);
    await page.goto("/ops/duty");
    await expect(page.locator('.shift[aria-current="time"]')).toContainText(
      "알림 꺼짐",
    );
    await expect(page.locator(".gap")).toContainText("상생지원단 없음");
    await openPush(page);
    await expect(button(page, "알림 켜기")).toBeVisible();
    await widths(page);
    for (let i = 0; i < 3; i++) await button(page, "다음 주").click();
    await expect(page.locator(".week-grid .shift")).toHaveCount(0);
    await button(page, "근무 추가").click();
    const dialog = page.getByRole("dialog");
    await button(page, "22~02").click();
    await dialog
      .getByRole("combobox", { name: "상생지원단", exact: true })
      .selectOption(user.user_id);
    await dialog
      .getByRole("combobox", { name: /예비 상생지원단원/ })
      .selectOption(people[1].user_id);
    await expect(dialog).toContainText("다음 날 02:00");
    await widths(page);
    state.reject = true;
    await button(page, "저장").click();
    await expect(dialog.getByRole("alert")).toContainText("근무 시간이 겹쳐요");
    state.reject = false;
    const before = state.refreshes;
    await button(page, "저장").click();
    const cell = page.locator(".week-grid .shift button");
    await expect(cell).toHaveText("22:00~02:00");
    await expect.poll(() => state.refreshes).toBeGreaterThan(before);
    expect(state.shifts[0]).toMatchObject(
      span(target.dates[0], "22:00", "02:00"),
    );
    await cell.click();
    await dialog.getByLabel("끝 시각").selectOption("02:30");
    await button(page, "저장").click();
    await expect(cell).toHaveText("22:00~02:30");
    await cell.click();
    await button(page, "삭제").click();
    await button(page, "삭제 확인").click();
    await expect(cell).toHaveCount(0);
    expect(state.shifts).toEqual([]);
    expect(state.writes).toHaveLength(4);
  });
}
