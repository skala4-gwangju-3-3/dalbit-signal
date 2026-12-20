import "server-only";
import { headers } from "next/headers";
import type { S } from "../labels";

// 로그인 보호(302)나 서버 오류처럼 확정된 실패는 30초 동안 다시 부르지 않는다. 매 요청마다 헛된 자기 호출이 나가지 않게 한다.
// 350ms 시간 초과는 한 번 느렸을 뿐일 수 있어 5초만 쉰다.
const FAIL_MS = 30_000;
const SLOW_MS = 5_000;
let resumeAt = 0;
// Only public settings are shared. Zone cookies and private receipts stay in the browser.
export async function publicConfig(): Promise<S["PublicConfig"] | undefined> {
  if (process.env.NEXT_PUBLIC_API_MOCKING === "on") return;
  const host = (await headers()).get("host");
  // Never use a request-supplied host as the fetch destination.
  const origin =
    host === "dalbit-signal.vercel.app"
      ? "https://dalbit-signal.vercel.app"
      : host === "localhost:3000"
        ? "http://127.0.0.1:8000"
        : null;
  if (!origin || Date.now() < resumeAt) return;
  resumeAt = 0;
  try {
    const response = await fetch(`${origin}/api/v1/public/config`, {
      next: { revalidate: 30 },
      redirect: "error",
      signal: AbortSignal.timeout(350),
    });
    if (response.ok) {
      const data: S["PublicConfig"] = await response.json();
      if (data?.features && typeof data.text_max === "number") return data;
    }
  } catch (e) {
    // On timeout or invalid JSON, Public uses its normal same-origin retry UI.
    if (e instanceof Error && (e.name === "TimeoutError" || e.name === "AbortError")) {
      resumeAt = Date.now() + SLOW_MS;
      return;
    }
  }
  resumeAt = Date.now() + FAIL_MS;
}
