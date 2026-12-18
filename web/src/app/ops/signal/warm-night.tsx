"use client";
import { Button } from "@/components/ui";

// 겨울에는 10℃ 미만 ×0.8이라 신호가 모두 초록이다. 계수는 그대로 두고, 누르면 가정값으로만 다시 계산한다(저장 없음).
export const warmNight = {
  wi_congest: "붐빔",
  wi_temp_c: 20,
  wi_precip: false,
} as const;

export function WarmNight({ on, apply }: { on: boolean; apply: () => void }) {
  return (
    <>
      <Button aria-pressed={on} onClick={apply}>
        따뜻한 금요일 밤(붐빔·20℃)으로 보기
      </Button>
      {on && (
        <small className="warm-note" role="status">
          가정값 · 실제 예보 아님 — 붐빔·20℃·비 없음으로 다시 계산한 모습이에요.
          노랑·빨강이면 가게에 할 일이 가요.{" "}
          <a href="/guest?role=merchant">가게 사장 역할로 할 일 보기 →</a>
        </small>
      )}
    </>
  );
}
