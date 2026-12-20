import { expect, test } from "vitest";
import { tooLong } from "./reason";

test("글자 수 한도 안내는 서버 설정값을 그대로 쓴다", () => {
  const ko = (s: string) => s;
  expect(tooLong(ko, 500)).toBe("500자 안으로 써 주세요");
  expect(tooLong(ko, 300)).toBe("300자 안으로 써 주세요");
  // 번역 문구 안의 500도 같은 값으로 바뀐다.
  expect(tooLong(() => "Use up to 500 characters.", 300)).toBe("Use up to 300 characters.");
  expect(tooLong(() => "请控制在500字以内", 1000)).toBe("请控制在1000字以内");
});
