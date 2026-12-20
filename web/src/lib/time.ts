import { formatNumber } from "./number";

const seoul = (iso: string) => new Date(Date.parse(iso) + 9 * 3600000);
export const day = (iso: string) => seoul(iso).toISOString().slice(0, 10);
const timeZone = "Asia/Seoul";
const hm = new Intl.DateTimeFormat("ko-KR", {
  timeZone,
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const md = new Intl.DateTimeFormat("ko-KR", {
  timeZone,
  month: "long",
  day: "numeric",
});
const weekday = new Intl.DateTimeFormat("ko-KR", {
  timeZone,
  weekday: "short",
});
const year = new Intl.DateTimeFormat("ko-KR", { timeZone, year: "numeric" });
// Relative labels follow the server's Seoul day, not the browser's time zone.
export function formatTime(
  iso: string | null | undefined,
  mode: "relative" | "date" | "full" | "clock" = "relative",
  now = new Date().toISOString(),
) {
  if (!iso) return "자료 없음";
  const d = new Date(iso),
    time = hm.format(d);
  if (mode === "clock") return time;
  if (mode === "relative") {
    if (day(iso) === day(now)) return time;
    const yesterday = day(new Date(Date.parse(now) - 86400000).toISOString());
    return `${day(iso) === yesterday ? "어제" : md.format(d)} ${time}`;
  }
  const prefix =
    mode === "date" && year.format(d) !== year.format(new Date(now))
      ? year.format(d) + " "
      : "";
  return `${prefix}${md.format(d)}(${weekday.format(d)})${mode === "full" ? " " + time : ""}`;
}
export function periodEnd(
  from: string,
  to: string,
  now = new Date().toISOString(),
) {
  const end = formatTime(to, "relative", now);
  return day(from) !== day(to) && day(to) === day(now) ? `오늘 ${end}` : end;
}
// "12월 12일 20:09" — 요일 없이 날짜와 시각(연도가 같은 해 기록용)
export const dateClock = (iso: string) =>
  `${md.format(new Date(iso))} ${hm.format(new Date(iso))}`;
export const clock = (iso?: string | null) => formatTime(iso, "clock");
export const dateTime = (iso?: string | null) => formatTime(iso, "full");
export const receivedAt = (iso: string, now: string) =>
  formatTime(iso, "relative", now);
// 접수·처리 시각. 서버의 오늘이 아닌 날이면 날짜를 붙인다(밤에 접수해 다음 날 아침에 회신된 민원).
export function stamp(language: string, now: string) {
  const other =
    language === "ko"
      ? null
      : new Intl.DateTimeFormat(language, {
          timeZone,
          month: "short",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        });
  return (iso: string) =>
    other && day(iso) !== day(now) ? other.format(new Date(iso)) : receivedAt(iso, now);
}
export function signalHour(date: string, hour: number) {
  const iso = new Date(
    Date.parse(date) + (hour < 6 ? 86400000 : 0),
  ).toISOString();
  return `${formatTime(iso, "date", iso)} ${hour}시`;
}
export function lastWeek(iso: string) {
  const start = seoul(iso);
  start.setUTCDate(start.getUTCDate() - 6);
  return { from: start.toISOString().slice(0, 10), to: day(iso) };
}
export function duration(minutes: number) {
  const min = Math.round(minutes);
  return `${min >= 60 ? formatNumber(Math.floor(min / 60)) + "시간 " : ""}${min % 60}분`;
}
// 24시간이 넘으면 일 단위로: "5일 2시간 지남"(122시간 21분 지남처럼 읽기 어려운 표기를 피한다)
export function longSpan(minutes: number) {
  const min = Math.round(minutes);
  if (min < 1440) return duration(min);
  const days = Math.floor(min / 1440);
  const hours = Math.floor((min % 1440) / 60);
  return `${formatNumber(days)}일${hours ? ` ${hours}시간` : ""}`;
}
export function remaining(seconds: number) {
  return `${longSpan(Math.ceil(Math.abs(seconds) / 60))} ${seconds < 0 ? "지남" : "남음"}`;
}
export function interval(ms?: number, fallback = 3000) {
  return (ms ?? fallback) || false;
}
export function draft(text: string, old?: { text: string; key: string }) {
  return { text, key: old?.text === text ? old.key : crypto.randomUUID() };
}
export function load<T>(key: string, initial: T): T {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "null") ?? initial;
  } catch {
    return initial;
  }
}
export function store(key: string, value?: unknown) {
  try {
    if (value === undefined) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* 제한된 브라우저에서도 현재 화면은 유지 */
  }
}
