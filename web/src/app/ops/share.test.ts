import { expect, test } from "vitest";
import { withScreenCounts, type ShareCounts } from "./share";

const base: ShareCounts = {
  all: 200,
  pending: 150,
  urgent: 3,
  escalated: 20,
  replied: 30,
  synthetic: false,
};

test("share line says the counts cover only the latest items when truncated", () => {
  const text = "요약\n18:00부터 민원 322건\n신호 · 보통";
  const cut = withScreenCounts(text, {
    ...base,
    truncated: { shown: 200, total: 322 },
  });
  expect(cut).toContain("최근 200건 기준");
  expect(cut).toContain("전체 322건");
  expect(withScreenCounts(text, base)).not.toContain("최근");
});
