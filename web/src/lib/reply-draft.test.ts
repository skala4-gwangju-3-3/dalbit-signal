import { beforeEach, expect, test, vi } from "vitest";
import { clearReplyDrafts, forgetReplyDraft, keepReplyDraftsOf, rememberReplyDraft, restoreReplyDraft } from "./reply-draft";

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
  rememberReplyDraft("u1", "a", { text: "안녕하세요 확인했습니다", text_ko: "" });
  rememberReplyDraft("u1", "b", { text: "다른 민원 글입니다", text_ko: "한국어" });
  expect(restoreReplyDraft("u1", "a")).toEqual({ text: "안녕하세요 확인했습니다", text_ko: "" });
  expect(restoreReplyDraft("u1", "b")?.text_ko).toBe("한국어");
  expect(restoreReplyDraft("u1", "c")).toBeUndefined();
});

test("localStorage에는 쓰지 않는다(탭을 닫으면 사라지게)", () => {
  rememberReplyDraft("u1", "a", { text: "개인정보가 들어갈 수 있는 글", text_ko: "" });
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(1);
});

test("빈 글을 저장하면 항목을 지운다", () => {
  rememberReplyDraft("u1", "a", { text: "내용", text_ko: "" });
  rememberReplyDraft("u1", "a", { text: "", text_ko: "" });
  expect(sessionStorage.length).toBe(0);
});

test("보낸 뒤에는 지운다", () => {
  rememberReplyDraft("u1", "a", { text: "내용", text_ko: "" });
  forgetReplyDraft("u1", "a");
  expect(restoreReplyDraft("u1", "a")).toBeUndefined();
});

test("로그아웃 때 모든 초안을 지우되 다른 항목은 건드리지 않는다", () => {
  rememberReplyDraft("u1", "a", { text: "내용", text_ko: "" });
  rememberReplyDraft("u1", "b", { text: "내용", text_ko: "" });
  sessionStorage.setItem("other", "keep");
  clearReplyDrafts();
  expect(restoreReplyDraft("u1", "a")).toBeUndefined();
  expect(restoreReplyDraft("u1", "b")).toBeUndefined();
  expect(sessionStorage.getItem("other")).toBe("keep");
});

test("깨진 값이나 저장소 오류는 무시한다", () => {
  sessionStorage.setItem("dalbit.reply-draft.u1/a", "{not json");
  expect(restoreReplyDraft("u1", "a")).toBeUndefined();
  sessionStorage.setItem("dalbit.reply-draft.u1/a", JSON.stringify({ text: 5 }));
  expect(restoreReplyDraft("u1", "a")).toBeUndefined();
});

test("다른 계정이 같은 민원을 열어도 앞 계정의 초안은 되살리지 않는다", () => {
  rememberReplyDraft("u1", "a", { text: "민원인 전화번호가 든 글", text_ko: "" });
  expect(restoreReplyDraft("u2", "a")).toBeUndefined();
  expect(restoreReplyDraft("u1", "a")?.text).toBe("민원인 전화번호가 든 글");
  // 같은 민원에 두 계정이 따로 쓴 글도 서로 덮어쓰지 않는다
  rememberReplyDraft("u2", "a", { text: "두 번째 직원 글", text_ko: "" });
  expect(restoreReplyDraft("u1", "a")?.text).toBe("민원인 전화번호가 든 글");
  forgetReplyDraft("u2", "a");
  expect(restoreReplyDraft("u1", "a")).toBeDefined();
});

test("계정이 바뀌면 현재 계정 것만 남기고 지운다(둘러보기·예전 형식 포함)", () => {
  rememberReplyDraft("u1", "a", { text: "내용", text_ko: "" });
  rememberReplyDraft("u2", "b", { text: "내용", text_ko: "" });
  sessionStorage.setItem("dalbit.reply-draft.old-id", JSON.stringify({ text: "예전 형식", text_ko: "" }));
  sessionStorage.setItem("other", "keep");
  keepReplyDraftsOf("u2");
  expect(restoreReplyDraft("u1", "a")).toBeUndefined();
  expect(sessionStorage.getItem("dalbit.reply-draft.old-id")).toBeNull();
  expect(restoreReplyDraft("u2", "b")?.text).toBe("내용");
  keepReplyDraftsOf(undefined);
  expect(restoreReplyDraft("u2", "b")).toBeUndefined();
  expect(sessionStorage.getItem("other")).toBe("keep");
});
