/** 이 기기(브라우저)에 내가 넣은 민원을 기억한다. 서버로는 아무것도 보내지 않는다. */
export const MY_REPORTS_KEY = "dalbit_my_reports";
export const MY_REPORTS_MAX = 10;
export const MY_REPORTS_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export const DRAFT_TTL_MS = 24 * 60 * 60 * 1000;

export type MyReport = {
  code: string;
  token: string;
  zone: string;
  at: number;
};

function valid(v: unknown, now: number): v is MyReport {
  if (!v || typeof v !== "object") return false;
  const r = v as Record<string, unknown>;
  return (
    typeof r.code === "string" &&
    r.code !== "" &&
    typeof r.token === "string" &&
    r.token !== "" &&
    typeof r.zone === "string" &&
    typeof r.at === "number" &&
    Number.isFinite(r.at) &&
    now - r.at < MY_REPORTS_TTL_MS
  );
}

/** 최근 순. 7일이 지났거나 깨진 항목은 버리고 저장소에서도 지운다. */
export function readMyReports(now = Date.now()): MyReport[] {
  try {
    const raw = JSON.parse(localStorage.getItem(MY_REPORTS_KEY) ?? "null");
    if (!Array.isArray(raw)) return [];
    const list = raw.filter((v): v is MyReport => valid(v, now));
    if (list.length !== raw.length) {
      if (list.length) localStorage.setItem(MY_REPORTS_KEY, JSON.stringify(list));
      else localStorage.removeItem(MY_REPORTS_KEY);
    }
    return list.sort((a, b) => b.at - a.at).slice(0, MY_REPORTS_MAX);
  } catch {
    return [];
  }
}

export function saveMyReport(
  item: Omit<MyReport, "at"> & { at?: number },
  now = Date.now(),
) {
  try {
    const next: MyReport = { ...item, at: item.at ?? now };
    const rest = readMyReports(now).filter((r) => r.code !== next.code);
    localStorage.setItem(
      MY_REPORTS_KEY,
      JSON.stringify([next, ...rest].slice(0, MY_REPORTS_MAX)),
    );
  } catch {
    /* 사파리 개인 모드 등: 조용히 무시 */
  }
}

export const statusHref = (r: Pick<MyReport, "code" | "token">) =>
  `/s/${encodeURIComponent(r.code)}?t=${encodeURIComponent(r.token)}`;

const DRAFT_PREFIX = "dalbit.draft.";
const draftKey = (token: string) => DRAFT_PREFIX + token;
/** 저장소의 초안 키 전부(어느 QR의 것이든). */
function draftKeys(): string[] {
  const keys: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k?.startsWith(DRAFT_PREFIX)) keys.push(k);
  }
  return keys;
}
/** 다시 열리지 않는 다른 QR의 만료된 초안도 읽을 때 함께 치운다. */
function sweepDrafts(now: number) {
  for (const k of draftKeys()) {
    try {
      const d = JSON.parse(localStorage.getItem(k) ?? "null");
      if (!(d && now - d.at < DRAFT_TTL_MS)) localStorage.removeItem(k);
    } catch {
      localStorage.removeItem(k);
    }
  }
}
type Draft = { text: string; key: string };

/** 쓰던 접수 초안. 24시간이 지났거나 시각이 없는 옛 값은 지운다. */
export function readDraft(token: string, now = Date.now()): Draft {
  const none = { text: "", key: "" };
  try {
    sweepDrafts(now);
    const d = JSON.parse(localStorage.getItem(draftKey(token)) ?? "null");
    if (d && typeof d.text === "string")
      return { text: d.text, key: String(d.key ?? "") };
  } catch {
    /* 깨진 값·막힌 저장소는 빈 초안 */
  }
  return none;
}

export function saveDraft(token: string, d: Draft, now = Date.now()) {
  try {
    localStorage.setItem(draftKey(token), JSON.stringify({ ...d, at: now }));
  } catch {
    /* 제한된 브라우저에서도 현재 화면은 유지 */
  }
}

export function clearDraft(token: string) {
  try {
    localStorage.removeItem(draftKey(token));
  } catch {
    /* 무시 */
  }
}

/** 이 기기에 남긴 초안과 내 민원 토큰을 모두 지운다. */
export function clearThisDevice(token: string) {
  clearDraft(token);
  try {
    for (const k of draftKeys()) localStorage.removeItem(k);
    localStorage.removeItem(MY_REPORTS_KEY);
  } catch {
    /* 무시 */
  }
}
