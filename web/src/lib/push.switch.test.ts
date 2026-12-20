import { beforeEach, expect, test, vi } from "vitest";

// L36: 서버는 다른 활성 계정이 쓰는 endpoint를 409로 거부한다. 화면은 구독을 새로 만들어 한 번 더 등록한다.
const posts: { endpoint: string }[] = [];
let taken: string[] = [];
class Problem extends Error {
  constructor(public status: number) {
    super("이 기기는 다른 계정에서 알림을 받고 있어요.");
  }
}
vi.mock("./api/client", () => ({
  csrf: { "X-CSRF": "1" },
  Problem,
  api: {
    POST: (_: string, o: { body: { endpoint: string } }) => {
      posts.push({ endpoint: o.body.endpoint });
      return Promise.resolve({ endpoint: o.body.endpoint });
    },
  },
  result: (p: Promise<{ endpoint: string }>) =>
    p.then((r) => {
      if (taken.includes(r.endpoint)) throw new Problem(409);
      return {};
    }),
}));
const make = (endpoint: string) => ({
  endpoint,
  toJSON: () => ({ keys: { auth: "a", p256dh: "p" } }),
  unsubscribe: vi.fn(async () => true),
});
const old = make("https://push.example/old");
const fresh = make("https://push.example/new");
let current: ReturnType<typeof make> | null = old;
const data = new Map<string, string>();
beforeEach(() => {
  posts.length = 0;
  taken = [old.endpoint];
  current = old;
  old.unsubscribe.mockClear();
  fresh.unsubscribe.mockClear();
  data.clear();
  data.set("dalbit.push.targets", JSON.stringify(["staff:before"]));
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
  });
  vi.stubGlobal("Notification", { permission: "granted" });
  vi.stubGlobal("atob", (s: string) => s);
  const manager = {
    getSubscription: async () => current,
    subscribe: async () => (current = fresh),
  };
  vi.stubGlobal("navigator", {
    serviceWorker: {
      register: async () => ({}),
      ready: Promise.resolve({ pushManager: manager }),
    },
  });
  old.unsubscribe.mockImplementation(async () => {
    current = null;
    return true;
  });
});

test("409면 구독을 새로 만들어 새 endpoint로 다시 등록한다", async () => {
  const { enable } = await import("./push");
  await expect(enable({ user: "me" }, "AAAA")).resolves.toBe(true);
  expect(posts.map((p) => p.endpoint)).toEqual([old.endpoint, fresh.endpoint]);
  expect(old.unsubscribe).toHaveBeenCalledOnce();
  expect(JSON.parse(data.get("dalbit.push.targets")!)).toEqual(["staff:me"]);
});

test("새 endpoint도 거부되면 새 구독을 정리하고 오류를 낸다", async () => {
  taken = [old.endpoint, fresh.endpoint];
  const { enable } = await import("./push");
  await expect(enable({ user: "me" }, "AAAA")).rejects.toMatchObject({ status: 409 });
  expect(fresh.unsubscribe).toHaveBeenCalledOnce();
});
