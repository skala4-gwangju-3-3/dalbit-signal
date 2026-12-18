// '내 민원' 화면이 다음에 서버를 다시 읽기까지의 간격(ms). 0이면 멈춘다.
// 최종 회신(replied)·처리 안 함(hidden)에서만 멈춘다. 지자체 이관(escalated) 뒤에도
// 상생지원단 회신이 올 수 있어 계속 읽는다. 서버가 0을 줘도(구버전 응답) 느린 주기로 잇는다.
export const HANDOFF_POLL_MS = 60000;
export function receiptPoll(p: { status: string; poll_after_ms: number }) {
  if (p.status === "replied" || p.status === "hidden") return 0;
  if (p.status === "escalated") return p.poll_after_ms || HANDOFF_POLL_MS;
  return p.poll_after_ms;
}
