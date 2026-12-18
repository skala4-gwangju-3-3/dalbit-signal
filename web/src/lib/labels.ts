import type { components } from "./api/schema";
export type S = components["schemas"];
export const status = {
  received: "접수",
  assigned: "접수",
  acked: "열람",
  resolved: "조치 완료",
  replied: "회신 완료",
  escalated: "지자체 이관",
  hidden: "숨김",
};
export const step = {
  received: "접수",
  acked: "열람",
  resolved: "조치",
  replied: "회신",
};
export const category = {
  noise: "소음",
  trash: "쓰레기",
  passage: "통행 방해",
  smoking: "흡연",
  outdoor_area: "야외 영업",
  safety: "안전",
  other: "기타",
};
export const urgency = { urgent: "긴급", normal: "보통", low: "낮음" };
export const source = {
  ai: "AI 분류",
  cache: "AI 분류",
  rule: "규칙으로 분류",
  human: "상생지원단 수정",
};
export const review = {
  low_confidence: "AI 확신 낮음",
  urgent_without_safety_word: "긴급 근거 확인",
  manipulation_suspected: "조작 의심",
  spam_suspected: "장난 의심",
  abuse_suspected: "욕설 의심",
  pii_suspected: "개인정보 의심",
  ai_unavailable: "AI 응답 없음",
  foreign_language: "외국어",
};
export const resolve = {
  warned: "주의를 줌",
  cleaned: "정리함",
  not_applicable: "해당 없음",
  cannot_handle: "직접 하기 어려움",
};
export const hide = {
  spam: "장난",
  abuse: "욕설",
  duplicate: "중복",
  test: "시험",
};
export const tab = {
  review: "확인 필요",
  open: "처리할 것",
  awaiting_reply: "회신 대기",
  done: "끝남",
  all: "전체",
};
export const role = {
  merchant: "상생지원단",
  duty: "상생지원단",
  ops: "운영",
  gu: "지자체",
};
export const level = { green: "초록", yellow: "노랑", red: "빨강" };
export const fresh = {
  fresh: "최신",
  stale: "최신 아님",
  replay: "재생 자료",
  missing: "자료 없음",
};
export const notice = {
  new_report: "새 민원",
  ack_overdue: "열람 기한 지남",
  action_overdue: "조치 기한 지남",
  reply_due_4h: "회신 4시간 전",
  reply_due_1h: "회신 1시간 전",
  escalated: "지자체 이관",
  zone_alert: "구역 경보",
  review_needed: "확인 필요",
  shift_start: "곧 근무 시작",
  handover: "넘겨받은 미처리",
  duty_gap: "상생지원단 빈 시간",
};
export const reason = {
  required: "필수 항목입니다",
  too_long: "500자 안으로 써 주세요",
  too_short: "조금 더 길게 써 주세요",
  empty: "내용을 써 주세요",
  invalid_value: "입력한 값을 확인해 주세요",
  contains_phone: "전화번호가 들어 있습니다",
  contains_address: "주소가 들어 있습니다",
  contains_money: "금액이 들어 있습니다",
  contains_promise: "보상 약속이 들어 있습니다",
  contains_link: "링크가 들어 있습니다",
  contains_pii: "개인정보가 들어 있습니다",
};
export const events = {
  ...status,
  assigned: "가게 배정",
  rule_classified: "규칙으로 분류",
  ai_classified: "AI 분류",
  ai_failed: "AI 응답 없음",
  notified: "알림 보냄",
  undone: "되돌림",
  reassigned: "배정 수정",
  masked: "가리기",
  draft_created: "초안 작성",
  progress_replied: "진행 안내",
  progress_note: "진행 안내",
  auto_escalated: "지자체 자동 이관",
  grouped: "같은 민원으로 묶음",
  demo_aged: "가상 민원 시간 이동",
  demo_reverted: "시간 되돌림",
  feedback: "평가 도착",
};
export const lang = { ko: "한국어", en: "English", zh: "中文", ja: "日本語" };
export const keys = <T extends object>(o: T) =>
  Object.keys(o) as Array<keyof T>;
