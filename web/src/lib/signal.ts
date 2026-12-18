import type { S } from "./labels";
import { day, clock } from "./time";

export function nightDates(iso: string) {
  const today = day(iso);
  const yesterday = day(new Date(Date.parse(iso) - 86400000).toISOString());
  const time = clock(iso);
  return {
    night: time < "06:00" ? yesterday : today,
    compare: time < "18:00" ? yesterday : today,
    yesterday,
  };
}
const stages: S["CongestLevel"][] = ["여유", "보통", "약간 붐빔", "붐빔"];
export function comparison(rows: S["SignalCompare"]["rows"]) {
  const details = rows.map((row) => {
    const { forecast_congest: f, actual_congest: a } = row;
    const delta = f && a ? stages.indexOf(f) - stages.indexOf(a) : null;
    return {
      ...row,
      delta,
      difference:
        delta == null
          ? "—"
          : delta === 0
            ? "같음"
            : `예측이 ${Math.abs(delta)}단계 ${delta > 0 ? "높음" : "낮음"}`,
    };
  });
  const deltas = details.flatMap(({ delta }) => (delta == null ? [] : [delta]));
  const high = deltas.filter((x) => x > 0).length,
    low = deltas.filter((x) => x < 0).length;
  const bands = [1, 2, 3].map(
    (n) => deltas.filter((x) => Math.abs(x) === n).length,
  );
  return {
    details,
    total: deltas.length,
    matched: deltas.length - high - low,
    high,
    low,
    bands,
  };
}
export function subtotal(cell: S["SignalCell"]) {
  const sum = Object.values(cell.components).reduce(
    (n, c) => n + (c.score ?? 0) * c.weight,
    0,
  );
  // 점수는 소수 첫째 자리 반올림이라 계수로 나누면 오차가 0.05/계수까지 벌어진다(구성요소 쪽 반올림 0.05 포함).
  return Math.abs(sum - cell.score / cell.weather_multiplier.value) <=
    0.05 / cell.weather_multiplier.value + 0.05 + 1e-9
    ? sum.toFixed(1)
    : null;
}
