/** 이 기기(브라우저)에 내가 넣은 민원을 기억한다. 서버로는 아무것도 보내지 않는다. */
export const MY_REPORTS_KEY = "dalbit_my_reports";
export const MY_REPORTS_MAX = 10;
export const MY_REPORTS_TTL_MS = 30 * 24 * 60 * 60 * 1000;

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

/** 최근 순. 30일이 지났거나 깨진 항목은 버린다. */
export function readMyReports(now = Date.now()): MyReport[] {
  try {
    const raw = JSON.parse(localStorage.getItem(MY_REPORTS_KEY) ?? "null");
    if (!Array.isArray(raw)) return [];
    return raw
      .filter((v): v is MyReport => valid(v, now))
      .sort((a, b) => b.at - a.at)
      .slice(0, MY_REPORTS_MAX);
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
