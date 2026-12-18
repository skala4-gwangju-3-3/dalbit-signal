import { expect, test } from "vitest";
import { metricsScope, metricsTitle } from "./ops-labels";

test("상권을 고르면 그 상권 이름으로 제목을 만든다", () => {
  const s = metricsScope("kondae", false);
  expect(s).toBe("kondae");
  expect(metricsTitle(s, 11, 15)).toMatch(/^지표 · .+ · 최근 15일$/);
  expect(metricsTitle(s, 11, 15)).not.toContain("합계");
});

test("전체 합계 제목은 전체 보기일 때만 나온다", () => {
  expect(metricsTitle(metricsScope("all", false), 11, 15)).toBe("지표 · 전체 상권 11곳 합계 · 최근 15일");
  expect(metricsTitle(metricsScope("kondae", true), 11, 15)).toBe("지표 · 전체 상권 11곳 합계 · 최근 15일");
  expect(metricsTitle("all", undefined, undefined)).toBe("지표 · 전체 상권");
});
