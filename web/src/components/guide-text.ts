// 서버·클라이언트 모두에서 쓰는 안내 문구('use client' 파일 밖에 둬야 서버 화면이 값을 읽는다).
export type GuideText = { lines: string[]; guest?: boolean };

const readOnly =
  "둘러보기 중이라 보기 전용입니다. 처리·회신은 직원 로그인 뒤 할 수 있어요.";
const roleName = {
  merchant: "가게 사장",
  duty: "처리반",
  ops: "운영",
  gu: "지자체",
} as const;

// 직원 화면(둘러보기 모드)별 안내 문구. 역할 문구는 guest/roles.ts와 같은 사실만 쓴다.
export function staffGuide(path: string, role: string): GuideText {
  const name = roleName[role as keyof typeof roleName] ?? "직원";
  const here =
    path === "/ops/signal"
      ? "상권별 오늘 밤 신호와 계산 근거를 봐요."
      : path === "/ops/duty"
        ? "처리반 근무표를 봐요."
        : path === "/ops/system"
          ? "시스템 상태를 봐요."
          : path === "/m"
            ? role === "duty"
              ? "야간 생활민원 처리반이 가게 회신을 승인하고 근무표를 봐요."
              : "받은 민원을 열람하고 오늘 조치를 확인해요."
            : role === "gu"
              ? "24시간 안에 회신이 없는 민원을 넘겨받아요."
              : "상권 신호와 모든 민원을 한눈에 봐요.";
  return { lines: [`지금은 ${name} 화면입니다.`, here, readOnly], guest: true };
}

export const publicGuide: Record<"signal" | "data", GuideText> = {
  signal: {
    lines: [
      "상권별 오늘 밤 불편 위험을 초록·노랑·빨강으로 보여 줍니다.",
      "이 화면은 지금 다시 계산한 값이라, 오후 3시에 정해 둔 예보와 다를 수 있습니다.",
    ],
  },
  data: {
    lines: [
      "신호 계산에 쓰는 데이터와 출처, 개인정보를 어떻게 다루는지 적은 화면입니다.",
    ],
  },
};
