// 상단 메뉴 자리 확보용 "표시 힌트". 권한 판단에는 쓰지 않는다(권한은 항상 서버의 /me 기준).
// 서버가 첫 HTML부터 직전과 같은 메뉴·둘러보기 띠·알림 버튼 자리를 그리도록 쿠키에 둔다.
export type NavRole = "merchant" | "duty" | "ops" | "gu";
export type NavHint = {
  role: NavRole;
  guest: boolean;
  /** 알림 영역(.push-control)의 폭·높이(px, 0.1 단위). 0이면 알림 영역 없음 */
  pw: number;
  ph: number;
  /** 알림 영역 모양: 0 버튼만, 1 안내 글 있음, 2 "알림이 꺼졌어요" 안내 */
  pk: 0 | 1 | 2;
  /** 계정(이름·로그아웃) 폭(px) */
  aw: number;
};
export const NAV_COOKIE = "dalbit_nav";
const roles: NavRole[] = ["merchant", "duty", "ops", "gu"];

export function parseNavHint(raw: string | undefined | null): NavHint | null {
  const m = /^(merchant|duty|ops|gu)\.([gs])\.(\d{1,5})\.(\d{1,5})\.(\d{1,5})\.([012])$/.exec(raw ?? "");
  if (!m || !roles.includes(m[1] as NavRole)) return null;
  return { role: m[1] as NavRole, guest: m[2] === "g", pw: +m[3] / 10, ph: +m[4] / 10, aw: +m[5] / 10, pk: +m[6] as 0 | 1 | 2 };
}
// 0.1px 단위 정수로 적는다(반올림 오차로 메뉴가 0.2px씩 움직이지 않게).
const clamp = (n: number) => Math.min(99999, Math.max(0, Math.round(n * 10) || 0));
export function rememberNav(h: NavHint) {
  const value = `${h.role}.${h.guest ? "g" : "s"}.${clamp(h.pw)}.${clamp(h.ph)}.${clamp(h.aw)}.${h.pk}`;
  try {
    const secure = location.protocol === "https:" ? ";Secure" : "";
    document.cookie = `${NAV_COOKIE}=${value};path=/;max-age=604800;SameSite=Lax${secure}`;
  } catch {
    // 힌트가 없어도 화면은 정상 동작한다.
  }
}
export function forgetNav() {
  try {
    document.cookie = `${NAV_COOKIE}=;path=/;max-age=0;SameSite=Lax`;
  } catch {
    // 위와 같다.
  }
}
