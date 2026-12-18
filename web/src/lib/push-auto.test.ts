import { afterEach, beforeEach, expect, test, vi } from "vitest";

const h = vi.hoisted(() => ({
  config: { enabled: true, vapid_public_key: "AAAA" } as unknown,
  posts: [] as string[],
}));
vi.mock("./api/client", () => ({
  api: {
    GET: () => "config",
    POST: (path: string) => {
      h.posts.push(path);
      return "post";
    },
  },
  csrf: {},
  result: async (v: string) => {
    if (v === "config") return h.config;
    return {};
  },
}));
import { askPermission, autoEnable, canAutoNotify } from "./push";

const target = { code: "SS2-K7QM", token: "tok" };
const sub = {
  endpoint: "https://push.example/e",
  toJSON: () => ({ keys: { auth: "a", p256dh: "p" } }),
  unsubscribe: vi.fn(),
};
function env(permission: string, ask = vi.fn(async () => permission)) {
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => store.set(k, v),
    removeItem: (k: string) => store.delete(k),
  });
  vi.stubGlobal("Notification", {
    permission: "default",
    requestPermission: ask,
  });
  vi.stubGlobal("window", { PushManager: {}, Notification: {} });
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  vi.stubGlobal("navigator", {
    userAgent: "Mozilla/5.0 (Linux; Android 14) Chrome/120",
    platform: "Linux",
    maxTouchPoints: 5,
    serviceWorker: {
      register: async () => {},
      ready: Promise.resolve({
        pushManager: {
          getSubscription: async () => null,
          subscribe: async () => sub,
        },
      }),
      getRegistration: async () => ({
        pushManager: { getSubscription: async () => null },
      }),
    },
  });
  return ask;
}
beforeEach(() => {
  h.posts.length = 0;
  h.config = { enabled: true, vapid_public_key: "AAAA" };
});
afterEach(() => vi.unstubAllGlobals());

test("askPermission은 그 자리에서 곧바로 requestPermission을 부른다", () => {
  const ask = env("granted");
  void askPermission();
  expect(ask).toHaveBeenCalledTimes(1);
});

test("허용이면 접수 뒤 구독 POST까지 한다", async () => {
  env("granted");
  const result = await autoEnable(target, askPermission());
  expect(result).toBe("on");
  expect(h.posts).toEqual(["/api/v1/public/reports/{public_code}/push"]);
});

test("거절이면 구독 요청 없이 fail, 던지지 않는다", async () => {
  env("denied");
  expect(await autoEnable(target, askPermission())).toBe("fail");
  expect(h.posts).toEqual([]);
});

test("권한 창 응답이 늦어도 접수 쪽은 기다리지 않는다(Promise만 넘김)", async () => {
  let answer: (v: string) => void = () => {};
  env(
    "x",
    vi.fn(() => new Promise<string>((r) => (answer = r))),
  );
  const pending = autoEnable(target, askPermission());
  let settled = false;
  void pending.then(() => (settled = true));
  await Promise.resolve();
  expect(settled).toBe(false);
  answer("denied");
  expect(await pending).toBe("fail");
});

test("서버 알림이 꺼져 있으면 fail", async () => {
  env("granted");
  h.config = { enabled: false, vapid_public_key: null };
  expect(await autoEnable(target, askPermission())).toBe("fail");
  expect(await canAutoNotify()).toBe(false);
});

test("지원 환경이면 체크를 보이고, 미지원·앱 안·아이폰 사파리는 안내만", async () => {
  env("default");
  expect(await canAutoNotify()).toBe(true);
  vi.stubGlobal("Notification", undefined);
  vi.stubGlobal("window", {});
  expect(await canAutoNotify()).toBe(false);
  env("default");
  vi.stubGlobal("navigator", {
    ...navigator,
    userAgent: "iPhone KAKAOTALK 10",
  });
  expect(await canAutoNotify()).toBe(false);
  env("default");
  vi.stubGlobal("navigator", {
    ...navigator,
    userAgent: "Mozilla/5.0 (iPhone) Safari/604.1",
  });
  expect(await canAutoNotify()).toBe(false);
});

test("권한이 이미 거부된 폰은 안내만", async () => {
  env("default");
  vi.stubGlobal("Notification", { permission: "denied" });
  expect(await canAutoNotify()).toBe(false);
});
