"use client";
import { useState } from "react";
import { toast, Toaster } from "sonner";
import * as U from "@/components/ui";
import * as D from "@/components/ui/data-parts";
import type { S } from "@/lib/labels";
import { Problem } from "@/lib/api/client";
export default function Demo() {
  const [panel, set] = useState("");
  const [value, write] = useState("");
  const now = "2026-12-18T21:40:00+09:00";
  const report = {
    step: "received",
    steps: [
      { key: "received", done_at: now },
      { key: "acked", done_at: null },
      { key: "resolved", done_at: null },
      { key: "replied", done_at: null },
    ],
  } as S["PublicReportStatus"];
  return (
    <main className="phone stack">
      <Toaster />
      <h1>구성 요소</h1>
      <U.Banner>시연용</U.Banner>
      <U.Card>
        <U.Field label="이름" />
        <U.TextArea
          label="내용"
          value={value}
          onChange={(e) => write(e.target.value)}
        />
        <U.Button className="primary" onClick={() => toast("안내")}>
          알림
        </U.Button>
        <U.Button busy>저장</U.Button>
        <U.Badge>접수</U.Badge>
        <U.Hatch active>
          <D.SignalLight value="yellow" score={53} />
        </U.Hatch>
      </U.Card>
      <U.Table head={["이름", "건수"]} rows={[["민원", 1]]} />
      <U.Tabs items={{ a: "확인", b: "상세" }} value={panel} onSelect={set} />
      {panel === "a" && (
        <U.Dialog title="확인" close={() => set("")}>
          확인합니다
        </U.Dialog>
      )}
      {panel === "b" && (
        <U.Drawer title="상세" close={() => set("")}>
          내용
        </U.Drawer>
      )}
      <D.StepBar report={report} />
      <D.Timeline items={[{ at: now, kind: "received" }]} />
      <D.Countdown
        deadline={{
          state: "warn",
          due_at: now,
          done_at: null,
          remaining_s: 120,
        }}
      />
      <U.EmptyState />
      <U.ErrorState error={new Problem(403)} retry={() => set("")} />
      <U.Skeleton />
    </main>
  );
}
