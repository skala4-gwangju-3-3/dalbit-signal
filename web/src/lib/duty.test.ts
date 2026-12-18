import { test, expect } from "vitest";
import { at, gapLabel, nextLabel, replaceWeek, span, week } from "./duty";
import type { S } from "./labels";

const now = "2026-12-27T15:00:00Z";
test("서울 월요일부터 다음 월요일 직전까지, 연말·자정 경계", () => {
  const { from, to, dates } = week(now);
  expect(from).toBe(at("2026-12-28"));
  expect(to).toBe(at("2027-01-04"));
  expect(week("2026-12-27T14:59:59Z").to).toBe(from);
  expect(week(now, 1).from).toBe(to);
  expect(dates).toHaveLength(7);
  expect(span(dates[6], "22:30", "02:00")).toEqual({
    starts_at: at("2027-01-03", "22:30"),
    ends_at: at("2027-01-04", "02:00"),
  });
  expect(gapLabel(span(dates[1], "02:00", "06:00"), now)).toBe(
    "내일 02:00~06:00 처리반 없음",
  );
  expect(nextLabel(at(dates[4], "22:00"))).toBe("금 22:00");
});

test("교체할 때 다른 근무는 그대로 두고 읽기 전용 필드는 전송하지 않는다", () => {
  const { from, to } = week(now);
  const area_id = "seongsu-cafe";
  const slot = {
    ...span("2026-12-28", "18:00", "22:00"),
    user_id: "a",
    backup_user_id: "b",
  };
  const change = {
    ...span("2026-12-28", "22:00", "02:00"),
    user_id: "b",
    backup_user_id: null,
  };
  const roster: S["DutyRoster"] = {
    area_id,
    from,
    to,
    people: [],
    server_time: now,
    items: [
      {
        ...slot,
        area_id,
        id: 1,
        user_name: "김처리반",
        backup_user_name: "박처리반",
      },
    ],
  };
  expect(replaceWeek(roster, undefined, change)).toEqual({
    area_id,
    from,
    to,
    shifts: [slot, change],
  });
  expect(replaceWeek(roster, 1, change).shifts).toEqual([change]);
  expect(replaceWeek(roster, 1).shifts).toEqual([]);
  expect(roster.items[0].user_id).toBe("a");
  const carry = { ...roster.items[0], ...span("2026-12-27", "22:00", "02:00") };
  const sunday = { ...change, ...span("2027-01-03", "22:00", "02:00") };
  expect(replaceWeek({ ...roster, items: [carry] }, undefined, sunday)).toEqual(
    {
      area_id,
      from,
      to: sunday.ends_at,
      shifts: [sunday],
    },
  );
});
