import { test, expect } from "vitest";
import { category } from "./labels";
import { handoffHint, recommendedOwner } from "./handoff";

test("민원 유형 7개 모두 추천 담당이 있다", () => {
  for (const k of Object.keys(category)) {
    expect(handoffHint[k], k).toBeTruthy();
    expect(recommendedOwner(k, "normal")).toContain(handoffHint[k]);
  }
  expect(Object.keys(handoffHint).sort()).toEqual(Object.keys(category).sort());
});
test("긴급이거나 안전이면 112·119가 앞에 온다", () => {
  expect(recommendedOwner("trash", "urgent")).toBe("먼저 112·119 → 청소 담당");
  expect(recommendedOwner("safety", "normal")).toMatch(/^먼저 112·119/);
  expect(recommendedOwner("noise", "low")).not.toContain("먼저");
});
test("빈 값·모르는 유형은 민원 총괄", () => {
  for (const c of [undefined, null, "", "weird", "constructor"])
    expect(recommendedOwner(c, "normal")).toContain("민원 총괄");
  expect(recommendedOwner("weird", "urgent")).toMatch(/^먼저 112·119 → 민원 총괄/);
});
