import { test, expect } from "vitest";
import { readFileSync } from "node:fs";
import { parse } from "yaml";
import { setupServer } from "msw/node";
import { handlers } from "../mocks/handlers";
import * as labels from "./labels";
import * as ops from "./ops-labels";
import {
  clock,
  dateTime,
  draft,
  duration,
  remaining,
  interval,
  receivedAt,
  periodEnd,
  lastWeek,
  signalHour,
} from "./time";
import { formatNumber, formatUnits } from "./number";

test("수집 기간은 서울 자정을 넘을 때 끝 날짜를 밝힌다", () => {
  const now = "2026-12-31T15:01:00Z";
  const start = "2026-12-30T15:00:00Z";
  expect(periodEnd(start, "2026-12-31T15:00:00Z", now)).toBe("오늘 00:00");
  expect(periodEnd(now, now, now)).toBe("00:01");
  expect(periodEnd("2026-12-29T15:00:00Z", start, now)).toBe("어제 00:00");
});

const schemas = parse(readFileSync("../contracts/openapi.yaml", "utf8"))
  .components.schemas;
test("접수 시각은 서버의 한국 날짜를 기준으로 연말 자정을 구분한다", () => {
  const now = "2026-12-31T15:01:00Z";
  expect(receivedAt("2026-12-31T15:00:00Z", now)).toBe("00:00");
  expect(receivedAt("2026-12-31T14:50:00Z", now)).toBe("어제 23:50");
  expect(receivedAt("2026-12-30T23:50:00+09:00", now)).toBe("12월 30일 23:50");
});
test("모든 사용자 라벨이 계약에 맞는다", () => {
  const sets = {
    Category: labels.category,
    Urgency: labels.urgency,
    ReportStatus: labels.status,
    PublicStep: labels.step,
    ReportTab: labels.tab,
    Role: labels.role,
    AiSource: labels.source,
    ReviewReason: labels.review,
    ResolveCode: labels.resolve,
    HideReason: labels.hide,
    SignalLevel: labels.level,
    ForecastBasis: ops.forecast,
    NoiseBasis: ops.noise,
    Freshness: labels.fresh,
    AreaId: ops.areas,
    Lang: labels.lang,
    FieldReason: labels.reason,
  };
  expect(Object.keys(ops.areas)).toEqual(schemas.AreaId.enum);
  for (const [k, set] of Object.entries(sets))
    expect(Object.keys(set).sort()).toEqual([...schemas[k].enum].sort());
  for (const [k, name, map] of [
    ["TimelineItem", "kind", labels.events],
    ["ReportEvent", "type", labels.events],
    ["Notification", "kind", labels.notice],
  ] as const)
    for (const code of schemas[k].properties[name].enum)
      expect(map).toHaveProperty(code);
});
test("AI 제공자와 모델의 원래 표기와 버전을 보존한다", () => {
  expect(ops.aiServiceName("Jev jev-1.14.0 (TypeSafe)")).toBe("Jev 1.14.0 (TypeSafe)");
  expect(ops.aiServiceName("Jev 1.14 (TypeSafe)")).toBe("Jev 1.14 (TypeSafe)");
  for (const name of ["OpenAI gpt-6-luna", "gpt-6-luna (OpenAI)"])
    expect(ops.aiServiceName(name)).toBe("GPT-6 luna (OpenAI)");
  expect(ops.aiServiceName("다른 모델 (제공자)")).toBe("다른 모델 (제공자)");
});
test("알림과 교대 예약 작업은 한국어로 표시한다", () => {
  expect(ops.systems["dalbit-push"]).toBe("알림 발송");
  expect(ops.systems["dalbit-roster"]).toBe("상생지원단 교대");
});
test("한국 시각", () => {
  expect(dateTime("2026-12-19T12:40:00Z")).toBe("12월 19일(토) 21:40");
  expect(clock("2026-12-18T15:00:00Z")).toBe("00:00");
  expect(lastWeek("2026-12-31T15:00:00Z")).toEqual({
    from: "2026-12-26",
    to: "2027-01-01",
  });
});
test("신호는 자정부터 다음 날의 날짜와 요일을 쓴다", () => {
  expect(signalHour("2026-12-16", 18)).toBe("12월 16일(수) 18시");
  expect(signalHour("2026-12-31", 0)).toBe("1월 1일(금) 0시");
});
test("직원 화면의 수량만 천 단위로 나눈다", () => {
  expect(formatNumber(999)).toBe("999");
  expect(formatNumber(1000)).toBe("1,000");
  expect(formatNumber(2311)).toBe("2,311");
  expect(formatUnits("2026-12-16 · 12000건 중 2345건 · 센서 1234")).toBe(
    "2026-12-16 · 12,000건 중 2,345건 · 센서 1234",
  );
  expect(duration(60000)).toBe("1,000시간 0분");
});
test("남은 시간과 지남", () => {
  expect(duration(438.5)).toBe("7시간 19분");
  expect(duration(59.6)).toBe("1시간 0분");
  expect(duration(3.1)).toBe("3분");
  expect(remaining(0)).toBe("0분 남음");
  expect(remaining(-1)).toBe("1분 지남");
  expect(remaining(7140)).toBe("1시간 59분 남음");
  expect(remaining(-(122 * 3600 + 21 * 60))).toBe("5일 2시간 지남");
  expect(remaining(-24 * 3600)).toBe("1일 지남");
  expect(remaining(-(23 * 3600 + 59 * 60))).toBe("23시간 59분 지남");
});
test("폴링 간격과 정지", () => {
  expect(interval(0)).toBe(false);
  expect(interval()).toBe(3000);
  expect(interval(15000)).toBe(15000);
});
test("다시 보낼 때만 같은 키", () => {
  const d = draft("민원");
  expect(draft("민원", d).key).toBe(d.key);
  expect(draft("변경", d).key).not.toBe(d.key);
});
test("MSW 직원 POST 위조 방지", async () => {
  const server = setupServer(...handlers);
  server.listen({ onUnhandledFrame: "error" });
  try {
    const res = await fetch("http://localhost/api/v1/auth/logout", {
      method: "POST",
    });
    expect(res.status).toBe(403);
  } finally {
    server.close();
  }
});
