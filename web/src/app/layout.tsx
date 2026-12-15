import type { ReactNode } from "react";

export const metadata = { title: "달빛신호등", description: "0단계 뼈대" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body style={{ margin: 0, fontFamily: "system-ui, sans-serif" }}>{children}</body>
    </html>
  );
}
