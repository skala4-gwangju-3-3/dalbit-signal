"use client";
import { useResource } from "@/lib/resource";
import { config } from "@/lib/api/client";
import { Brand, Wait } from "./ui";
import type { S } from "@/lib/labels";
import type { ReactNode } from "react";
export function Public({
  children,
  wide = false,
  initial,
  pending,
}: {
  children: (cfg: S["PublicConfig"]) => ReactNode;
  wide?: boolean;
  initial?: S["PublicConfig"];
  pending?: ReactNode;
}) {
  const q = useResource(initial ? undefined : config);
  const cfg = initial ?? q.data;
  return (
    <>
      <Brand>{wide && <a href="/login" title="운영진·개발자 전용">직원용 로그인</a>}</Brand>
      <main className={wide ? "wrap stack" : "phone stack"}>
        {!cfg && pending}
        {cfg ? children(cfg) : <Wait q={q} />}
      </main>
    </>
  );
}
