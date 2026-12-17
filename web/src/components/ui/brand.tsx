import type { ReactNode } from "react";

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

export function Brand({ children }: { children?: ReactNode }) {
  return (
    <header className="nav noPrint">
      <Wordmark />
      {children}
    </header>
  );
}
