import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { comparison, nightDates, subtotal } from "./signal";
import type { S } from "./labels";

test("서울 시각 06시부터 다음 밤, 18시부터 당일 비교 후보", () => {
  expect(nightDates("2026-12-31T20:59:59Z")).toEqual({
    night: "2026-12-31",
    compare: "2026-12-31",
    yesterday: "2026-12-31",
  });
  expect(nightDates("2027-01-01T06:00:00+09:00")).toMatchObject({
    night: "2027-01-01",
    compare: "2026-12-31",
  });
  expect(nightDates("2027-01-01T18:00:00+09:00").compare).toBe("2027-01-01");
});
test("비교는 두 혼잡 단계만 사용하고 빠진 자료를 분모에서 뺀다", () => {
  const pairs: [S["CongestLevel"] | null, S["CongestLevel"] | null][] = [
    ["보통", "보통"],
    ["보통", "여유"],
    ["보통", "붐빔"],
    ["붐빔", "여유"],
    [null, "약간 붐빔"],
    ["여유", null],
  ];
  const result = comparison(
    pairs.map(([forecast_congest, actual_congest], hour) => ({
      forecast_congest,
      actual_congest,
      hour,
      match: false,
    })),
  );
  expect(result).toMatchObject({
    total: 4,
    matched: 1,
    high: 2,
    low: 1,
    bands: [1, 1, 1],
  });
  expect(result.details.map((row) => row.difference)).toEqual([
    "같음",
    "예측이 1단계 높음",
    "예측이 2단계 낮음",
    "예측이 3단계 높음",
    "—",
    "—",
  ]);
  expect(comparison([]).total).toBe(0);
});
test("반올림 오차 범위를 벗어난 가중합은 노출하지 않는다", () => {
  const b: S["SignalBoard"] = JSON.parse(
    readFileSync("../contracts/mock/signals_board.json", "utf8"),
  );
  const c = b.cells[0];
  expect(subtotal(c)).toBe("44.6");
  expect(subtotal({ ...c, score: c.score + 0.099 })).toBe("44.6");
  expect(subtotal({ ...c, score: c.score + 0.101 })).toBeNull();
});
