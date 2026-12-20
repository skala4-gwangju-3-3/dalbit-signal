import { expect, test } from "vitest";
import { dict, translate } from "./messages";

const langs = ["en", "zh", "ja"] as const;
const hangul = /[가-힣]/;

test("B-10 시민 화면 오류·대기 문구는 모든 언어에 번역이 있다", () => {
  const keys = [
    "이 화면을 볼 권한이 없습니다",
    "이미 처리된 민원입니다",
    "잠시 뒤에 다시 보내 주세요(",
    "인터넷 연결을 확인해 주세요",
    "서버에 잠시 문제가 있어요. 잠시 뒤 다시 시도해 주세요",
    "요청을 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요",
    "다시 시도",
    "문의 번호",
    "불러오는 중…",
    "필수 항목입니다",
    "전화번호가 들어 있습니다",
    "개인정보가 들어 있습니다",
    "가상 민원",
    "시간 이동",
    ")",
    "분 뒤",
  ];
  for (const l of langs) {
    const w = translate(l);
    for (const k of keys) {
      expect(w[k], `${l}: ${k}`).toBeTruthy();
      expect(w[k], `${l}: ${k}`).not.toMatch(hangul);
    }
  }
});

test("B-11 접수증이 가리키는 화면 이름은 그 화면의 제목과 같다", () => {
  for (const l of langs) {
    const w = translate(l);
    const title = w["내 민원"];
    for (const k of ["회신은 메일과 내 민원 화면으로 받아요", "회신은 내 민원 화면으로 받아요"]) {
      if (l === "en") expect(w[k].toLowerCase()).toContain("report screen");
      else expect(w[k], `${l}: ${k}`).toContain(title);
    }
  }
});

test("B-11 같은 것을 한 낱말로: 중국어는 投诉만, 일본어는 相談만", () => {
  const zh = Object.values(translate("zh")).join("\n");
  expect(zh).not.toMatch(/举报/);
  const ja = Object.values(translate("ja")).join("\n");
  expect(ja).not.toMatch(/通報|報告/);
});

test("R2R-10 번역 사전은 네 언어의 개수가 같다(순서로 짝을 맞춘다)", () => {
  const n = dict.ko.length;
  for (const l of langs) expect(dict[l].length, l).toBe(n);
  expect(new Set(dict.ko).size, "ko 키 중복").toBe(n);
  for (const l of langs) {
    const w = translate(l);
    // 짝이 어긋나면 번역이 없는 키가 한국어나 'm12' 같은 자리 표시로 남는다.
    for (const k of dict.ko) expect(w[k], `${l}: ${k}`).not.toMatch(/^m\d+$/);
  }
});

test("R2R-02 외국어 화면용 '처음 화면' 문구가 네 언어에 있다", () => {
  for (const l of langs) expect(translate(l)["처음 화면"], l).toMatch(/^[^가-힣]+$/);
});
