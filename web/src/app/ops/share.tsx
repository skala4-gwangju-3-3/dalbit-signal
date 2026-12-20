import { useContext, useRef, useState } from "react";
import { toast } from "@/lib/toast";
import { api, result } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { areaOptions } from "@/lib/ops-labels";
import { Button, GuestSession } from "@/components/ui";

export type ShareCounts = {
  all: number;
  pending: number;
  urgent: number;
  escalated: number;
  replied: number;
  synthetic: boolean;
  // 서버 전체가 화면에 받은 건수보다 많을 때(최신 200건 제한)
  truncated?: { shown: number; total: number } | null;
};
// 서버 요약의 "18:00부터 민원 N건…" 줄을 화면 목록과 같은 집계로 바꾼다.
export function withScreenCounts(text: string, c?: ShareCounts) {
  if (!c) return text;
  const line =
    `민원 전체 ${c.all}건 · 처리할 것 ${c.pending}(긴급 ${c.urgent}) · 지자체 이관 ${c.escalated} · 회신 완료 ${c.replied}` +
    (c.synthetic ? " · 가상 민원 포함" : "") +
    (c.truncated
      ? ` · 최근 ${c.truncated.shown}건 기준(서버 전체 ${c.truncated.total}건)`
      : "");
  const lines = text.split("\n");
  const i = lines.findIndex((l) => /부터 (?:신고|민원) \d+건/.test(l));
  if (i < 0) lines.splice(1, 0, line);
  else lines[i] = line;
  // 신호는 점수 기준이라 민원 수와 별개다. 한 줄로 밝힌다.
  const j = lines.findIndex((l) => l.startsWith("신호 ·"));
  if (j >= 0) lines[j] += " (점수 기준, 민원과 별개)";
  return lines.join("\n");
}
export default function Share({
  area,
  counts,
}: {
  area: S["AreaId"] | "all";
  counts?: ShareCounts;
}) {
  const guest = useContext(GuestSession);
  const [busy, setBusy] = useState(false);
  const [fallback, setFallback] = useState("");
  const [hint, setHint] = useState("");
  const content = useRef<HTMLParagraphElement>(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(fallback);
      setHint("복사했어요.");
    } catch {
      if (content.current)
        window.getSelection()?.selectAllChildren(content.current);
      setHint("선택한 글을 직접 복사해 주세요.");
    }
  }
  async function share() {
    setBusy(true);
    let text = "";
    try {
      const brief = await result(
        api.GET("/api/v1/ops/brief", {
          params: { query: { area_id: area } },
        }),
      );
      text = withScreenCounts(brief.text, counts);
      if (navigator.share) await navigator.share({ text });
      else {
        await navigator.clipboard.writeText(text);
        toast("복사했어요. 단톡방에 붙여 넣으세요");
      }
    } catch (e) {
      if (e instanceof Error && e.name === "AbortError") return;
      if (guest) {
        setFallback(
          text ||
            withScreenCounts(
              `${areaOptions[area]}${area.startsWith("yj-") ? "(달빛야장 1기)" : ""} 운영 현황\n${location.origin}/ops?area=${area}`,
              counts,
            ),
        );
        setHint(
          text
            ? "현황을 복사해서 공유하세요."
            : "요약을 불러오지 못해 주소만 표시해요.",
        );
      } else {
        toast("공유하지 못했어요. 연결과 브라우저 권한을 확인해 주세요.");
      }
    } finally {
      setBusy(false);
    }
  }
  if (fallback)
    return (
      <div className="share-wrap">
        <Button onClick={() => setFallback("")}>현황 공유</Button>
        <div className="card share-fallback">
        <p ref={content}>{fallback}</p>
        <div className="row">
          <small role="status">{hint}</small>
          <Button onClick={copy}>복사</Button>
          <Button onClick={() => setFallback("")}>닫기</Button>
        </div>
        </div>
      </div>
    );
  return (
    <Button onClick={share} busy={busy && "준비 중…"}>
      현황 공유
    </Button>
  );
}
