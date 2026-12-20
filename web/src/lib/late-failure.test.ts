import { describe, expect, it } from "vitest";
import { Problem } from "@/lib/api/client";
import { lateFailureToast } from "./late-failure";

describe("lateFailureToast (닫은 창의 실패 토스트)", () => {
  it("브라우저 원문(TypeError: Failed to fetch)을 한국어 문구로 바꾼다", () => {
    const m = lateFailureToast("숨기기", new TypeError("Failed to fetch"));
    expect(m).toBe("숨기기: 저장하지 못했어요. 인터넷 연결을 확인해 주세요");
    expect(m).not.toMatch(/fetch/i);
  });
  it("Problem 이면 그 메시지를 쓴다", () => {
    const m = lateFailureToast("회신", new Problem(500));
    expect(m).toBe("회신: 저장하지 못했어요. 서버에 잠시 문제가 있어요. 잠시 뒤 다시 시도해 주세요");
  });
  it("작업 이름이 없으면 '저장'", () => {
    expect(lateFailureToast("", "x")).toBe("저장: 저장하지 못했어요. 인터넷 연결을 확인해 주세요");
  });
});
