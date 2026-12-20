import { expect, test } from "vitest";
import { cronSummary, systems } from "./ops-labels";

test("V2-07 키가 없으면(0108 전 DB) 아무것도 그리지 않는다", () => {
  expect(cronSummary(undefined)).toBeNull();
});
test("V2-07 한 줄 요약 문구", () => {
  const s = cronSummary({ window_min: 15, total: 6, ok: 4, purge_failed: false })!;
  expect(s.text).toBe("최근 15분 내부 호출 6건 중 성공 4건");
  expect(s.warn).toBe(false);
  expect(s.purge).toBe(false);
});
test("V2-07 성공 0이고 전체 3 이상이면 경고, 2건이면 경고 아님", () => {
  expect(cronSummary({ window_min: 15, total: 3, ok: 0, purge_failed: false })!.warn).toBe(true);
  expect(cronSummary({ window_min: 15, total: 2, ok: 0, purge_failed: false })!.warn).toBe(false);
  expect(cronSummary({ window_min: 15, total: 0, ok: 0, purge_failed: false })!.warn).toBe(false);
});
test("V2-07 purge_failed", () => {
  expect(cronSummary({ window_min: 15, total: 5, ok: 5, purge_failed: true })!.purge).toBe(true);
});
test("V2-07 새 예약 작업 이름표", () => {
  expect(systems["dalbit-cron-purge"]).toBe("예약 실행 기록 정리");
});
