import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Problem } from "@/lib/api/client";
import { DeadEnd } from "./dead-end";

test("오류 화면에서 처음 화면으로 돌아가고 문의 번호는 작은 안내로만 둔다", () => {
  const html = renderToStaticMarkup(
    <DeadEnd error={new Problem(404, { request_id: "abc123" } as never)}>민원을 찾을 수 없습니다</DeadEnd>,
  );
  expect(html).toContain('href="/"');
  expect(html).toContain("처음 화면으로");
  expect(html).toContain("문의 시 알려 주세요: abc123");
  expect(html).not.toContain("문의 번호");
});

test("heading을 켜면 못 찾음 문구가 페이지 제목(h1)이 된다", () => {
  const html = renderToStaticMarkup(
    <DeadEnd heading error={new Problem(404, {} as never)}>민원을 찾을 수 없습니다</DeadEnd>,
  );
  expect(html).toMatch(/<h1[^>]*>민원을 찾을 수 없습니다<\/h1>/);
  // 이미 제목이 있는 화면(접수 화면 안)에서는 h1을 또 만들지 않는다.
  expect(renderToStaticMarkup(<DeadEnd error={new Problem(404, {} as never)}>민원을 찾을 수 없습니다</DeadEnd>)).not.toContain("<h1");
});
