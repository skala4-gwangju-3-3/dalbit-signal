import { useState } from "react";
import { toast } from "sonner";
import { api, result } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { Button } from "@/components/ui";

export default function Share({ area }: { area: S["AreaId"] | "all" }) {
  const [busy, setBusy] = useState(false);
  async function share() {
    setBusy(true);
    try {
      const { text } = await result(
        api.GET("/api/v1/ops/brief", {
          params: { query: { area_id: area } },
        }),
      );
      if (navigator.share) await navigator.share({ text });
      else {
        await navigator.clipboard.writeText(text);
        toast("복사했어요. 단톡방에 붙여 넣으세요");
      }
    } catch (e) {
      if (!(e instanceof Error && e.name === "AbortError"))
        toast("공유하지 못했어요. 연결과 브라우저 권한을 확인해 주세요.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Button onClick={share} busy={busy && "준비 중…"}>
      현황 공유
    </Button>
  );
}
