import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { clearToasts, dismiss, getSnapshot, pause, resume, toast } from "./toast";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  clearToasts();
  vi.useRealTimers();
});
const ids = () => getSnapshot().items.map((i) => i.id);

test("5초 뒤 사라진다", () => {
  toast("a", { id: "a" });
  vi.advanceTimersByTime(4900);
  expect(ids()).toEqual(["a"]);
  vi.advanceTimersByTime(200);
  expect(ids()).toEqual([]);
});

test("최대 3개만 보이고 나머지는 외 N건, 자리가 나면 올라와 5초를 새로 센다", () => {
  for (const id of ["a", "b", "c", "d", "e"]) toast(id, { id });
  expect(ids()).toEqual(["a", "b", "c"]);
  expect(getSnapshot().more).toBe(2);
  dismiss("a");
  expect(ids()).toEqual(["b", "c", "d"]);
  expect(getSnapshot().more).toBe(1);
  vi.advanceTimersByTime(4000);
  expect(ids()).toEqual(["b", "c", "d"]);
  vi.advanceTimersByTime(1100);
  // b·c·d는 5초가 지나 사라지고, 대기하던 e는 올라온 뒤 5초를 새로 센다.
  expect(ids()).toEqual(["e"]);
  vi.advanceTimersByTime(4800);
  expect(ids()).toEqual(["e"]);
  vi.advanceTimersByTime(200);
  expect(ids()).toEqual([]);
});

test("마우스를 올리면 멈추고 떼면 남은 시간만 이어 간다", () => {
  toast("a", { id: "a" });
  vi.advanceTimersByTime(3000);
  pause("a");
  vi.advanceTimersByTime(60000);
  expect(ids()).toEqual(["a"]);
  resume("a");
  vi.advanceTimersByTime(1900);
  expect(ids()).toEqual(["a"]);
  vi.advanceTimersByTime(200);
  expect(ids()).toEqual([]);
});

test("같은 id는 한 번만 쌓이고 닫으면 바로 사라진다", () => {
  toast("a", { id: "x" });
  toast("b", { id: "x" });
  expect(getSnapshot().items).toHaveLength(1);
  expect(getSnapshot().items[0].text).toBe("b");
  dismiss("x");
  expect(ids()).toEqual([]);
});
