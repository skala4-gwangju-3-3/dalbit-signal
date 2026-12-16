import { formatNumber } from "./number";

const seoul = (iso: string) => new Date(Date.parse(iso) + 9 * 3600000);
export function clock(iso?: string | null) {
  return iso ? seoul(iso).toISOString().slice(11, 16) : "자료 없음";
}
export function dateTime(iso?: string | null) {
  if (!iso) return "자료 없음";
  const d = seoul(iso);
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일(${"일월화수목금토"[d.getUTCDay()]}) ${clock(iso)}`;
}
export const day = (iso: string) => seoul(iso).toISOString().slice(0, 10);
export function receivedAt(iso: string, now: string) {
  const received = day(iso);
  if (received === day(now)) return clock(iso);
  const yesterday = seoul(now);
  yesterday.setUTCDate(yesterday.getUTCDate() - 1);
  const d = seoul(iso);
  const label =
    received === yesterday.toISOString().slice(0, 10)
      ? "어제"
      : `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일`;
  return `${label} ${clock(iso)}`;
}
export function signalHour(date: string, hour: number) {
  // The night beginning on `date` includes the next morning until 06:00 KST.
  const d = new Date(date + "T00:00:00Z");
  if (hour < 6) d.setUTCDate(d.getUTCDate() + 1);
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일(${"일월화수목금토"[d.getUTCDay()]}) ${hour}시`;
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
export function remaining(seconds: number) {
  return `${duration(Math.ceil(Math.abs(seconds) / 60))} ${seconds < 0 ? "지남" : "남음"}`;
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
