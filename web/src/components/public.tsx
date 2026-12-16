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
}: {
  children: (cfg: S["PublicConfig"]) => ReactNode;
  wide?: boolean;
  initial?: S["PublicConfig"];
}) {
  const q = useResource(initial ? undefined : config);
  const cfg = initial ?? q.data;
  return (
    <>
      <Brand>{wide && <a href="/login">직원 로그인</a>}</Brand>
      <main className={wide ? "wrap stack" : "phone stack"}>
        {cfg ? children(cfg) : <Wait q={q} />}
      </main>
    </>
  );
}
