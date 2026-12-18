import type { S } from "./labels";
import { clock, day } from "./time";

const weekday = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  weekday: "short",
});
export const nextLabel = (iso: string) =>
  `${weekday.format(new Date(iso))} ${clock(iso)}`;
export const at = (date: string, time = "00:00") => `${date}T${time}:00+09:00`;
// Calendar arithmetic on Seoul date keys, independent of the device's DST.
export const plus = (date: string, days: number) =>
  new Date(Date.parse(date) + days * 86400000).toISOString().slice(0, 10);
export function week(iso: string, offset = 0) {
  const today = day(iso);
  const monday = plus(
    today,
    offset * 7 - ((new Date(today).getUTCDay() + 6) % 7),
  );
  return {
    dates: Array.from({ length: 7 }, (_, i) => plus(monday, i)),
    from: at(monday),
    to: at(plus(monday, 7)),
  };
}
export function span(date: string, start: string, end: string) {
  return {
    starts_at: at(date, start),
    ends_at: at(end <= start ? plus(date, 1) : date, end),
  };
}
export function gapLabel(gap: S["DutyGap"], now: string) {
  const prefix = day(gap.starts_at) === day(now) ? "오늘" : "내일";
  return `${prefix} ${clock(gap.starts_at)}~${clock(gap.ends_at)} 상생지원단 없음`;
}
export type Slot = S["DutyRosterPut"]["shifts"][number];
export function replaceWeek(
  roster: S["DutyRoster"],
  id?: number,
  change?: Slot,
): S["DutyRosterPut"] {
  const { area_id, from, to, items } = roster;
  // GET includes carry-over from Sunday. PUT replaces only shifts that start in range.
  const shifts: Slot[] = items
    .filter(
      (item) =>
        item.id !== id && Date.parse(item.starts_at) >= Date.parse(from),
    )
    .map(({ starts_at, ends_at, user_id, backup_user_id }) => ({
      starts_at,
      ends_at,
      user_id,
      backup_user_id,
    }));
  if (change) shifts.push(change);
  shifts.sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at));
  // A Sunday night can run into Monday. The server requires every end within to.
  const end = shifts.reduce(
    (last, slot) =>
      Date.parse(slot.ends_at) > Date.parse(last) ? slot.ends_at : last,
    to,
  );
  return { area_id, from, to: end, shifts };
}
