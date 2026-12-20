import { expect, test } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { StepBar, Timeline } from "./ui/data-parts";
import { stamp } from "../lib/time";
import { translate } from "../lib/messages";

const now = "2026-12-19T09:40:00+09:00";
const items = [
  { at: "2026-12-18T23:10:00+09:00", kind: "received" as const },
  { at: "2026-12-19T09:30:00+09:00", kind: "replied" as const },
];

test("B-15 이틀에 걸친 처리 기록은 다른 날에만 날짜를 붙인다", () => {
  const html = renderToStaticMarkup(<Timeline items={items} at={stamp("ko", now)} />);
  expect(html).toContain("어제 23:10");
  expect(html).toMatch(/>09:30</);
});

test("B-15 단계 막대도 다른 날이면 날짜를 붙인다", () => {
  const report = {
    step: "replied",
    steps: [
      { key: "received", done_at: items[0].at },
      { key: "acked", done_at: null },
      { key: "resolved", done_at: null },
      { key: "replied", done_at: items[1].at },
    ],
  } as never;
  const html = renderToStaticMarkup(<StepBar report={report} at={stamp("ko", now)} />);
  expect(html).toContain("어제 23:10");
  expect(html).toContain("09:30");
});

test("B-15 외국어는 자기 언어로 날짜를 쓴다", () => {
  const en = stamp("en", now);
  expect(en(items[0].at)).not.toMatch(/[가-힣]/);
  expect(en(items[0].at)).toMatch(/Dec/);
  expect(en(items[1].at)).toBe("09:30");
  expect(translate("en")["내 민원"]).toBe("My report");
});
