import type { ReactNode } from "react";

// 브라우저 탭·방문 기록에서 화면을 구분할 수 있게 제목만 정한다.
export const metadata = { title: "화면별로 둘러보기 · 달빛신호등" };

export default function Layout({ children }: { children: ReactNode }) {
  return children;
}
