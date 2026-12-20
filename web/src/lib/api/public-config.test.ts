import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  headers: async () => new Headers({ host: "dalbit-signal.vercel.app" }),
}));

const ok = { features: {}, text_max: 500 };
let publicConfig: typeof import("./public-config").publicConfig;
beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetModules();
  ({ publicConfig } = await import("./public-config"));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("B-09 실패하면 30초 동안은 다시 부르지 않고, 지나면 다시 시도한다", async () => {
  const f = vi.fn().mockRejectedValue(new TypeError("redirect"));
  vi.stubGlobal("fetch", f);
  expect(await publicConfig()).toBeUndefined();
  expect(await publicConfig()).toBeUndefined();
  expect(await publicConfig()).toBeUndefined();
  expect(f).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(31_000);
  expect(await publicConfig()).toBeUndefined();
  expect(f).toHaveBeenCalledTimes(2);
});

test("B-09 성공하면 그대로 설정을 돌려주고 실패 기억을 만들지 않는다", async () => {
  const f = vi.fn().mockImplementation(async () => Response.json(ok));
  vi.stubGlobal("fetch", f);
  expect(await publicConfig()).toEqual(ok);
  expect(await publicConfig()).toEqual(ok);
  expect(f).toHaveBeenCalledTimes(2);
});

test("B-09 서버가 4xx·5xx를 줘도 실패로 기억한다", async () => {
  const f = vi.fn().mockImplementation(async () => new Response("no", { status: 401 }));
  vi.stubGlobal("fetch", f);
  await publicConfig();
  await publicConfig();
  expect(f).toHaveBeenCalledTimes(1);
});

test("B-09 시간 초과는 짧게(5초)만 쉬고, 확정 실패(302·4xx)는 30초 쉰다", async () => {
  const f = vi.fn().mockRejectedValue(new DOMException("timed out", "TimeoutError"));
  vi.stubGlobal("fetch", f);
  expect(await publicConfig()).toBeUndefined();
  expect(await publicConfig()).toBeUndefined();
  expect(f).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(6_000);
  f.mockImplementation(async () => Response.json(ok));
  expect(await publicConfig()).toEqual(ok);
  expect(f).toHaveBeenCalledTimes(2);
});

test("B-09 시간 초과 뒤 5초가 지나기 전에는 다시 부르지 않는다", async () => {
  const f = vi.fn().mockRejectedValue(new DOMException("timed out", "TimeoutError"));
  vi.stubGlobal("fetch", f);
  await publicConfig();
  vi.advanceTimersByTime(4_000);
  await publicConfig();
  expect(f).toHaveBeenCalledTimes(1);
});

test("B-09 302(redirect: error)는 6초 뒤에도 계속 쉰다", async () => {
  const f = vi.fn().mockRejectedValue(new TypeError("redirect"));
  vi.stubGlobal("fetch", f);
  await publicConfig();
  vi.advanceTimersByTime(6_000);
  await publicConfig();
  expect(f).toHaveBeenCalledTimes(1);
});
