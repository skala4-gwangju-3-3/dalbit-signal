import { formatNumber } from "./number";

// 화면 제목(metadata)은 두고, 안 읽은 알림 수만 앞에 붙이거나 뗀다.
export function withUnread(title: string, unread: number) {
  const base = title.replace(/^\(\d[\d,]*\) /, "") || "달빛신호등";
  return (unread ? `(${formatNumber(unread)}) ` : "") + base;
}
