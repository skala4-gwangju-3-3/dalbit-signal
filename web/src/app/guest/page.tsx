"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, csrf, Problem, result } from "@/lib/api/client";
import { Button } from "@/components/ui";

// Remounts (including Strict Mode) share the pending cookie exchange, not its result.
let pending: Promise<unknown> | undefined;
function enter() {
  return (pending ??= result(
    api.POST("/api/v1/auth/guest", {
      headers: csrf,
      signal: AbortSignal.timeout(15000),
    }),
  ).finally(() => {
    pending = undefined;
  }));
}

export default function Guest() {
  const router = useRouter();
  const [reason, fail] = useState("");
  useEffect(() => {
    if (reason) return;
    let active = true;
    enter().then(
      () => {
        if (active) router.replace("/ops");
      },
      (error) => {
        if (!active) return;
        const status = error instanceof Problem && error.status;
        fail(
          status === 429
            ? "요청이 많아요. 잠시 뒤 다시 시도해 주세요."
            : status === 404
              ? "지금은 둘러보기를 운영하지 않아요."
              : "운영 화면을 열지 못했어요. 연결을 확인해 주세요.",
        );
      },
    );
    return () => {
      active = false;
    };
  }, [router, reason]);
  return (
    <main className="phone stack">
      {!reason ? (
        <p role="status">운영 화면을 여는 중…</p>
      ) : (
        <>
          <p role="alert">{reason}</p>
          <Button className="primary big" onClick={() => fail("")}>
            다시 시도
          </Button>
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="foot" href="/">
            ← 처음 화면
          </a>
        </>
      )}
    </main>
  );
}
