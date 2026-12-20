import { expect, test, vi } from "vitest";
import { chunkRecoverScript } from "./chunk-recover";

function run(now: number, stored: string | null, online = true) {
  const store = new Map<string, string>();
  if (stored !== null) store.set("dalbit.chunk-reload", stored);
  const reload = vi.fn();
  const listeners: Record<string, (e: unknown) => void> = {};
  new Function("navigator", "sessionStorage", "location", "addEventListener", "Date", chunkRecoverScript)(
    { onLine: online },
    { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) },
    { origin: "https://x", reload },
    (name: string, fn: (e: unknown) => void) => (listeners[name] = fn),
    { now: () => now },
  );
  const fail = () => listeners.unhandledrejection({ reason: { name: "ChunkLoadError" } });
  return { fail, reload, store };
}

test("처음 덩어리 로드 실패에는 한 번 새로고침한다", () => {
  const t = run(1_000_000, null);
  t.fail();
  expect(t.reload).toHaveBeenCalledTimes(1);
  expect(t.store.get("dalbit.chunk-reload")).toBe("1000000");
});

test("60초 안에 또 실패하면 무한 새로고침을 막는다", () => {
  const t = run(1_030_000, "1000000");
  t.fail();
  expect(t.reload).not.toHaveBeenCalled();
});

test("한참 뒤(두 번째 배포)에는 다시 복구한다", () => {
  const t = run(1_000_000 + 61_000, "1000000");
  t.fail();
  expect(t.reload).toHaveBeenCalledTimes(1);
});

test("옛 형식 값('1')이 남아 있어도 복구를 막지 않는다", () => {
  const t = run(5_000_000, "1");
  t.fail();
  expect(t.reload).toHaveBeenCalledTimes(1);
});

test("오프라인이면 새로고침하지 않는다", () => {
  const t = run(1_000_000, null, false);
  t.fail();
  expect(t.reload).not.toHaveBeenCalled();
});
