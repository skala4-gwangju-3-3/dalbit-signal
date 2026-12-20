import { beforeEach, expect, test, vi } from "vitest";
import { clearReplyDrafts, forgetReplyDraft, rememberReplyDraft, restoreReplyDraft } from "./reply-draft";

// 시험 환경은 node라 브라우저 저장소가 없다. 같은 동작을 하는 가짜 저장소를 둔다.
function fake() {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; },
    key: (i: number) => [...m.keys()][i] ?? null,
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
    clear: () => m.clear(),
  };
}
beforeEach(() => {
  vi.stubGlobal("sessionStorage", fake());
  vi.stubGlobal("localStorage", fake());
});

test("민원별로 쓰던 회신 글을 저장하고 되살린다", () => {
  rememberReplyDraft("a", { text: "안녕하세요 확인했습니다", text_ko: "" });
  rememberReplyDraft("b", { text: "다른 민원 글입니다", text_ko: "한국어" });
  expect(restoreReplyDraft("a")).toEqual({ text: "안녕하세요 확인했습니다", text_ko: "" });
  expect(restoreReplyDraft("b")?.text_ko).toBe("한국어");
  expect(restoreReplyDraft("c")).toBeUndefined();
});

test("localStorage에는 쓰지 않는다(탭을 닫으면 사라지게)", () => {
  rememberReplyDraft("a", { text: "개인정보가 들어갈 수 있는 글", text_ko: "" });
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(1);
});

test("빈 글을 저장하면 항목을 지운다", () => {
  rememberReplyDraft("a", { text: "내용", text_ko: "" });
  rememberReplyDraft("a", { text: "", text_ko: "" });
  expect(sessionStorage.length).toBe(0);
});

test("보낸 뒤에는 지운다", () => {
  rememberReplyDraft("a", { text: "내용", text_ko: "" });
  forgetReplyDraft("a");
  expect(restoreReplyDraft("a")).toBeUndefined();
});

test("로그아웃 때 모든 초안을 지우되 다른 항목은 건드리지 않는다", () => {
  rememberReplyDraft("a", { text: "내용", text_ko: "" });
  rememberReplyDraft("b", { text: "내용", text_ko: "" });
  sessionStorage.setItem("other", "keep");
  clearReplyDrafts();
  expect(restoreReplyDraft("a")).toBeUndefined();
  expect(restoreReplyDraft("b")).toBeUndefined();
  expect(sessionStorage.getItem("other")).toBe("keep");
});

test("깨진 값이나 저장소 오류는 무시한다", () => {
  sessionStorage.setItem("dalbit.reply-draft.a", "{not json");
  expect(restoreReplyDraft("a")).toBeUndefined();
  sessionStorage.setItem("dalbit.reply-draft.a", JSON.stringify({ text: 5 }));
  expect(restoreReplyDraft("a")).toBeUndefined();
});
