import "server-only";
import { headers } from "next/headers";
import type { S } from "../labels";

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
  if (!origin) return;
  try {
    const response = await fetch(`${origin}/api/v1/public/config`, {
      next: { revalidate: 30 },
      redirect: "error",
      signal: AbortSignal.timeout(350),
    });
    if (!response.ok) return;
    const data: S["PublicConfig"] = await response.json();
    if (data?.features && typeof data.text_max === "number") return data;
  } catch {
    // On timeout or invalid JSON, Public uses its normal same-origin retry UI.
    return;
  }
}
