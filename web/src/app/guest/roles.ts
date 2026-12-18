import type { S } from "@/lib/labels";

// 민원인 카드는 로그인 세션 없이 /try(연습 체험)로 간다. 다른 네 역할과 다르게 움직이므로 설명에 밝힌다.
export const residentRole = {
  name: "민원인",
  description: "연습 체험 — 실제 가게로 가지 않아요. 민원부터 회신까지 해 봐요.",
  path: "/try",
} as const;

export const guestRoles = [
  {
    role: "merchant",
    name: "가게 사장",
    description: "받은 민원을 열람하고 오늘 조치를 확인해요.",
    path: "/m",
  },
  {
    role: "duty",
    name: "처리반",
    description: "야간 생활민원 처리반이 가게 회신을 승인하고 근무표를 봐요.",
    path: "/m",
  },
  {
    role: "ops",
    name: "운영",
    description: "상권 신호와 모든 민원을 한눈에 봐요.",
    path: "/ops",
  },
  {
    role: "gu",
    name: "지자체",
    description: "24시간 안에 회신이 없는 민원을 넘겨받아요.",
    path: "/ops",
  },
] as const satisfies {
  role: S["Role"];
  name: string;
  description: string;
  path: "/m" | "/ops";
}[];
