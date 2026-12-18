import type { S } from "@/lib/labels";

// 민원인 카드는 로그인 세션 없이 첫 화면의 사용법 영상 칸으로 간다. 다른 역할과 다르게 움직이므로 설명에 밝힌다.
export const residentRole = {
  name: "민원인",
  description: "사용법 영상 보기 — QR로 민원을 보내고 회신을 받는 모습을 짧게 보여 드려요.",
  path: "/#howto",
} as const;

export const guestRoles = [
  {
    role: "duty",
    name: "상생지원단",
    description: "맡은 가게의 민원을 확인하고 회신을 승인·지자체 이관해요.",
    path: "/m",
  },
  {
    role: "ops",
    name: "운영",
    description: "상생지원단이 하는 일과 함께 근무표, 시연\u00a0관리, 지자체\u00a0이관\u00a0목록을 봐요.",
    path: "/ops",
  },
] as const satisfies {
  role: S["Role"];
  name: string;
  description: string;
  path: "/m" | "/ops";
}[];
