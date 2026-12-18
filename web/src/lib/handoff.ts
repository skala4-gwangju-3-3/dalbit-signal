// 자치구 인계 때 보여 주는 '추천 담당'. 표시만 하며 인계 기준·API는 바뀌지 않는다.
// 구마다 부서 이름이 달라 특정 부서명 대신 담당 분야 이름으로 쓴다.
// 근거: 본선준비/야간개발/EA_근거.md
export const handoffHint: Record<string, string> = {
  noise: "생활소음(환경) 담당 · 손님 소란은 112",
  trash: "청소 담당",
  passage: "도로·가로 정비(적치물) 담당",
  smoking: "보건소 금연 담당",
  outdoor_area: "식품위생(옥외영업) 담당",
  safety: "안전 담당",
  other: "민원 총괄 (120 다산콜)",
};
export const handoffFallback = "민원 총괄 (120 다산콜)";
export const emergencyFirst = "먼저 112·119";
export function recommendedOwner(
  category?: string | null,
  urgency?: string | null,
): string {
  const base =
    (category && Object.hasOwn(handoffHint, category)
      ? handoffHint[category]
      : "") || handoffFallback;
  return urgency === "urgent" || category === "safety"
    ? `${emergencyFirst} → ${base}`
    : base;
}
