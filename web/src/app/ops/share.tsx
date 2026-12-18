import { useContext, useRef, useState } from "react";
import { toast } from "sonner";
import { api, result } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { areaOptions } from "@/lib/ops-labels";
import { Button, GuestSession } from "@/components/ui";

export default function Share({ area }: { area: S["AreaId"] | "all" }) {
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
      text = brief.text;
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
            `${areaOptions[area]}${area.startsWith("yj-") ? "(달빛야장 1기)" : ""} 운영 현황\n${location.origin}/ops?area=${area}`,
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
      <div className="card share-fallback">
        <p ref={content}>{fallback}</p>
        <div className="row">
          <small role="status">{hint}</small>
          <Button onClick={copy}>복사</Button>
          <Button onClick={() => setFallback("")}>닫기</Button>
        </div>
      </div>
    );
  return (
    <Button onClick={share} busy={busy && "준비 중…"}>
      현황 공유
    </Button>
  );
}
