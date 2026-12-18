"use client";
import { Button } from "@/components/ui";

// 비·눈이 오면 점수에 ×0.9다. 계수는 그대로 두고, 누르면 가정값으로만 다시 계산한다(저장 없음).
export const warmNight = {
  wi_congest: "붐빔",
  wi_precip: true,
} as const;

export function WarmNight({ on, apply }: { on: boolean; apply: () => void }) {
  return (
    <>
      <Button aria-pressed={on} onClick={apply}>
        비 오는 밤(붐빔·비 ×0.9)으로 보기
      </Button>
      {on && (
        <small className="warm-note" role="status">
          가정값 · 실제 예보 아님 — 붐빔·비로 다시 계산한 모습이에요(비·눈이면 ×0.9).
          노랑·빨강이면 가게에 할 일이 가요.{" "}
          <a href="/guest?role=merchant">가게 사장 역할로 할 일 보기 →</a>
        </small>
      )}
    </>
  );
}
