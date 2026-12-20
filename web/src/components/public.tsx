"use client";
import { useResource } from "@/lib/resource";
import { config } from "@/lib/api/client";
import { Brand, Wait } from "./ui";
import { Words } from "./ui/words";
import { useWords } from "./language";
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
  const t = useWords(cfg?.features.i18n ?? true);
  return (
    <Words.Provider value={t}>
      <Brand>{wide && <a href="/login" title="운영진·개발자 전용">직원용 로그인</a>}</Brand>
      <main className={wide ? "wrap stack" : "phone stack"}>
        {!cfg && pending}
        {cfg ? children(cfg) : <Wait q={q} />}
        {!cfg && q.error != null && (
          // 서버가 잠깐 안 될 때도 막다른 길이 되지 않게 처음 화면 링크를 둔다.
          // eslint-disable-next-line @next/next/no-html-link-for-pages
          <a className="foot" href="/">← 처음 화면</a>
        )}
      </main>
    </Words.Provider>
  );
}
