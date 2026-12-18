"use client";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

export function Wordmark() {
  return (
    <strong className="brand">
      <i aria-hidden="true" />
      <span>
        <span className="moon">달빛</span>신호등
      </span>
    </strong>
  );
}

// 직원 화면(/m·/ops)에서는 로고가 링크가 아니다(기존 동작). 공개 화면에서는 처음 화면(/)으로 간다.
const staffPaths = /^\/(m|ops)(\/|$)/;

export function Brand({ children }: { children?: ReactNode }) {
  const path = usePathname();
  const home = !(path && staffPaths.test(path));
  return (
    <header className="nav noPrint">
      {home ? (
        // / serves a standalone HTML document, not an App Router page.
        // eslint-disable-next-line @next/next/no-html-link-for-pages
        <a href="/" className="brandLink" aria-label="달빛신호등 처음 화면">
          <Wordmark />
        </a>
      ) : (
        <Wordmark />
      )}
      {children}
    </header>
  );
}
