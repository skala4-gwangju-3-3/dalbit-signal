import { afterEach, expect, test, vi } from "vitest";
import { pick, rememberLanguage } from "./language";

afterEach(() => vi.unstubAllGlobals());

test("R2R-11 저장소가 막혀 있어도 고른 언어를 오류·대기 문구에 넘긴다", () => {
  const blocked = {
    getItem: () => {
      throw new Error("denied");
    },
    setItem: () => {
      throw new Error("denied");
    },
  };
  vi.stubGlobal("localStorage", blocked);
  vi.stubGlobal("navigator", { language: "ko-KR" });
  vi.stubGlobal("dispatchEvent", () => true);
  expect(pick(true)).toBe("ko");
  rememberLanguage("en");
  expect(pick(true)).toBe("en");
});

test("R2R-11 언어 선택이 없는 화면(enabled=false)은 항상 한국어다", () => {
  vi.stubGlobal("navigator", { language: "en-US" });
  expect(pick(false)).toBe("ko");
});
