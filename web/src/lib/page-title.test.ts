import { expect, test } from "vitest";
import { withUnread } from "./page-title";

test("알림 수만 앞에 붙이고 화면 제목은 그대로 둔다", () => {
  expect(withUnread("근무표 · 달빛신호등", 3)).toBe("(3) 근무표 · 달빛신호등");
  expect(withUnread("(3) 근무표 · 달빛신호등", 1_200)).toBe(
    "(1,200) 근무표 · 달빛신호등",
  );
  expect(withUnread("(3) 근무표 · 달빛신호등", 0)).toBe("근무표 · 달빛신호등");
  expect(withUnread("", 0)).toBe("달빛신호등");
});
