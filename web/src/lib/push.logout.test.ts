import { beforeEach, expect, test, vi } from "vitest";

const calls: { method: string; path: string; body: unknown }[] = [];
const sub = { endpoint: "https://push.example/e1", unsubscribe: vi.fn(async () => true) };
vi.mock("./api/client", () => ({
  csrf: { "X-CSRF": "1" },
  api: {
    DELETE: (path: string, o: { body: unknown }) => {
      calls.push({ method: "DELETE", path, body: o.body });
      return Promise.resolve({ data: {}, response: { ok: true, status: 200 } });
    },
  },
  result: (p: Promise<unknown>) => p.then(() => ({})),
}));
const data = new Map<string, string>();
beforeEach(() => {
  calls.length = 0;
  data.clear();
  sub.unsubscribe.mockClear();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
  });
  vi.stubGlobal("navigator", {
    serviceWorker: { getRegistration: async () => ({ pushManager: { getSubscription: async () => sub } }) },
  });
});

test("deletes subscription even when owner list names another", async () => {
  data.set("dalbit.push.targets", JSON.stringify(["staff:other-user"]));
  const { disable } = await import("./push");
  await disable({ user: "me" }, true);
  expect(calls).toHaveLength(1);
  expect(calls[0]).toMatchObject({ method: "DELETE", path: "/api/v1/push/subscriptions", body: { endpoint: sub.endpoint } });
  expect(sub.unsubscribe).toHaveBeenCalled();
  expect(data.has("dalbit.push.targets")).toBe(false);
});

test("소유자 목록이 비어 있어도 로그아웃이면 지운다", async () => {
  const { disable } = await import("./push");
  await disable({ user: "me" }, true);
  expect(calls).toHaveLength(1);
});

test("로그아웃이 아닌 해제는 남의 소유 구독을 건드리지 않는다", async () => {
  data.set("dalbit.push.targets", JSON.stringify(["staff:other-user"]));
  const { disable } = await import("./push");
  await disable({ user: "me" });
  expect(calls).toHaveLength(0);
});
