import { expect, test } from "vitest";
import {
  BAD_EMAIL,
  NEED_CONSENT,
  emailIssue,
  mailStatus,
  replyEmailBody,
} from "./reply-email";
import { translate } from "./messages";

test("회신 이메일은 선택 칸이고, 형식과 동의를 차례로 본다", () => {
  expect(emailIssue("", false)).toBe("");
  expect(emailIssue("   ", false)).toBe("");
  expect(emailIssue("a@b", true)).toBe(BAD_EMAIL);
  expect(emailIssue("a@b.c", true)).toBe(BAD_EMAIL);
  expect(emailIssue("a b@c.kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue("a@@b.kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue("a".repeat(250) + "@b.kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue("민원@example.kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue("a,b@example.kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue('"a"@example.kr', true)).toBe(BAD_EMAIL);
  expect(emailIssue("=?utf-8?q?a=0Ab?=@example.kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue("a@b..kr", true)).toBe(BAD_EMAIL);
  expect(emailIssue("kim.minwon+1@mail.example.co.kr", true)).toBe("");
  expect(emailIssue(" minwon@example.kr ", false)).toBe(NEED_CONSENT);
  expect(emailIssue(" minwon@example.kr ", true)).toBe("");
  expect(emailIssue("a".repeat(248) + "@b.kr", true)).toBe("");
});

test("요청에는 공백을 뺀 이메일만 싣고, 빈 칸이면 필드를 보내지 않는다", () => {
  expect(replyEmailBody("  ", true)).toEqual({});
  expect(replyEmailBody(" a@b.kr ", true)).toEqual({
    reply_email: "a@b.kr",
    reply_email_consent: true,
  });
});

test("민원인 화면의 새 문구는 en·zh·ja 번역이 같은 자리에 있다", () => {
  const notice =
    "이름·전화번호는 받지 않아요. 이메일은 적은 분만 받아 회신을 보내는 데만 쓰고, 최종 회신 7일 뒤 지웁니다. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 이메일은 AI에 보내지 않습니다. 민원 글 보관 기간은 아직 정하지 않았습니다.";
  for (const [lang, first, last] of [
    ["en", "Email for replies (optional)", "We do not collect your name or phone"],
    ["zh", "接收回复的邮箱（选填）", "不收集姓名和电话号码"],
    ["ja", "返信を受け取るメールアドレス（任意）", "氏名・電話番号"],
  ]) {
    const words = translate(lang);
    expect(words["회신 받을 이메일 (선택)"]).toBe(first);
    expect(words[notice].startsWith(last)).toBe(true);
    expect(words[BAD_EMAIL]).not.toBe(BAD_EMAIL);
    expect(words[NEED_CONSENT]).not.toBe(NEED_CONSENT);
  }
});

test("직원 상세의 메일 줄은 0인 숫자를 생략한다", () => {
  expect(mailStatus({ sent: 0, pending: 0, failed: 0 }).join(" · ")).toBe(
    "메일 회신 대상",
  );
  expect(mailStatus({ sent: 1, pending: 0, failed: 2 }).join(" · ")).toBe(
    "메일 회신 대상 · 보낸 메일 1통 · 못 보낸 메일 2통",
  );
});
