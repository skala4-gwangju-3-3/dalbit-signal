import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Problem } from "@/lib/api/client";
import { DeadEnd } from "./dead-end";

test("오류 화면에서 처음 화면으로 돌아가고 문의 번호는 작은 안내로만 둔다", () => {
  const html = renderToStaticMarkup(
    <DeadEnd error={new Problem(404, { request_id: "abc123" } as never)}>신고를 찾을 수 없습니다</DeadEnd>,
  );
  expect(html).toContain('href="/"');
  expect(html).toContain("처음 화면으로");
  expect(html).toContain("문의 시 알려 주세요: abc123");
  expect(html).not.toContain("문의 번호");
});
