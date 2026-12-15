"use client";
import { useResource } from "@/lib/resource";
import { config } from "@/lib/api/client";
import { Banner, Brand, Wait } from "./ui";
import type { S } from "@/lib/labels";
import type { ReactNode } from "react";
export function Public({
  children,
  wide = false,
}: {
  children: (cfg: S["PublicConfig"]) => ReactNode;
  wide?: boolean;
}) {
  const q = useResource(config);
  return (
    <>
      <Brand>{wide && <a href="/login">직원 로그인</a>}</Brand>
      <Banner>{q.data?.demo_banner}</Banner>
      <main className={wide ? "wrap stack" : "phone stack"}>
        {q.data ? children(q.data) : <Wait q={q} />}
      </main>
    </>
  );
}
