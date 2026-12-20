// '내 민원' 화면이 다음에 서버를 다시 읽기까지의 간격(ms). 0이면 멈춘다.
// 최종 회신(replied)·처리 안 함(hidden)에서만 멈춘다. 지자체 이관(escalated) 뒤에도
// 상생지원단 회신이 올 수 있어 계속 읽는다. 서버가 0을 줘도(구버전 응답) 느린 주기로 잇는다.
export const HANDOFF_POLL_MS = 60000;
export function receiptPoll(p: { status: string; poll_after_ms: number }) {
  if (p.status === "replied" || p.status === "hidden") return 0;
  if (p.status === "escalated") return p.poll_after_ms || HANDOFF_POLL_MS;
  return p.poll_after_ms;
}

// 서버는 server_time을 뺀 본문으로 ETag를 만들어, 바뀐 게 없으면 304를 준다. 그때 옛 응답을 그대로 쓰면
// 남은 시간이 멈춘다. 200을 받은 때의 서버-브라우저 시각 차이(skew)로 지금의 서버 시각을 다시 만든다.
export const clockSkew = (serverTime: string, now = Date.now()) => Date.parse(serverTime) - now;
export const withClock = <T extends { server_time: string }>(report: T, skew: number, now = Date.now()): T => ({
  ...report,
  server_time: new Date(now + skew).toISOString(),
});
