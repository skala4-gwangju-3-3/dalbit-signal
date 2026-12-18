import type { S } from "./labels";

export const BAD_EMAIL = "이메일 주소를 다시 확인해 주세요";
export const NEED_CONSENT = "이메일로 회신을 받으려면 동의에 체크해 주세요";
// 서버·DB와 글자 하나까지 같은 식(api/tests/test_reply_mail.py 가 세 곳을 대조한다): 앞뒤 공백을 뺀 뒤 6~254자, 영문·숫자와 . _ % + - 만.
const EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$/;

// 빈 칸은 선택 칸이라 문제없음("").
export function emailIssue(email: string, consent: boolean): string {
  const v = email.trim();
  if (!v) return "";
  if (v.length < 6 || v.length > 254 || !EMAIL.test(v)) return BAD_EMAIL;
  return consent ? "" : NEED_CONSENT;
}

// 접수 요청에 붙일 필드. 빈 칸이면 필드 자체를 보내지 않는다.
export function replyEmailBody(email: string, consent: boolean) {
  const v = email.trim();
  return v ? { reply_email: v, reply_email_consent: consent } : {};
}

// 직원 상세 첫 줄. 0인 숫자는 뺀다. 화면은 토막마다 줄바꿈 없이 " · "로 잇는다.
export function mailStatus(m: NonNullable<S["ReportDetail"]["reply_mail"]>) {
  return [
    "메일 회신 대상",
    m.sent ? `보낸 메일 ${m.sent}통` : "",
    m.pending ? `보내는 중 ${m.pending}통` : "",
    m.failed ? `못 보낸 메일 ${m.failed}통` : "",
  ].filter(Boolean);
}
