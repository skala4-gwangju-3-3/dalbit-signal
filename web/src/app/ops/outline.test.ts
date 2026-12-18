import { expect, test } from "vitest";
import { estimated, simplify } from "./outline";

const circle = (n: number, r = 0.0004) =>
  Array.from({ length: n + 1 }, (_, i) => {
    const t = ((i % n) / n) * 2 * Math.PI;
    return [127 + r * Math.cos(t), 37.5 + r * Math.sin(t)];
  });

test("추정 경계 4곳만 점선 대상이다", () => {
  expect([...estimated].sort()).toEqual(
    ["yj-kondae-mat", "yj-sadang-orak", "yj-serosu", "yj-sangbong"].sort(),
  );
});

test("단순화는 점 수를 줄이되 닫힌 고리와 모양을 유지한다", () => {
  const ring = circle(200);
  const out = simplify(ring);
  expect(out.length).toBeLessThan(ring.length);
  expect(out.length).toBeGreaterThanOrEqual(4);
  expect(out[0]).toEqual(out[out.length - 1]);
});

test("작은 고리는 그대로 둔다", () => {
  const tri = [[0, 0], [1, 0], [1, 1], [0, 0]];
  expect(simplify(tri)).toBe(tri);
});
