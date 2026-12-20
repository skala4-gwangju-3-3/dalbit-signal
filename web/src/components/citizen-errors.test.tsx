import { expect, test } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Problem } from "../lib/api/client";
import { translate } from "../lib/messages";
import { ErrorState } from "./ui";
import { Words } from "./ui/words";

const info = (code: string, message: string, extra: object = {}) =>
  ({ code, message, request_id: "req_1", ...extra }) as never;
const html = (error: unknown, t?: (s: string) => string) =>
  renderToStaticMarkup(
    t ? (
      <Words.Provider value={t}>
        <ErrorState error={error} />
      </Words.Provider>
    ) : (
      <ErrorState error={error} />
    ),
  );
const english = () => {
  const w = translate("en");
  return (s: string) => w[s] ?? s;
};

test("B-06 409는 서버가 준 문구를 그대로 보인다", () => {
  const out = html(
    new Problem(409, info("CONFLICT_STATE", "되돌릴 수 있는 시간(10초)이 지났어요.")),
  );
  expect(out).toContain("되돌릴 수 있는 시간(10초)이 지났어요.");
  expect(out).not.toContain("이미 처리된 민원입니다");
});

test("B-06 409 ALREADY_DONE이거나 문구가 없으면 기존 문구", () => {
  expect(html(new Problem(409, info("ALREADY_DONE", "이미 처리된 작업이에요.")))).toContain(
    "이미 처리된 민원입니다",
  );
  expect(html(new Problem(409))).toContain("이미 처리된 민원입니다");
});

test("B-10 외국어를 고르면 오류·문의 번호·다시 시도가 번역된다", () => {
  const t = english();
  const out = renderToStaticMarkup(
    <Words.Provider value={t}>
      <ErrorState error={new Problem(500, info("INTERNAL", "x"))} retry={() => {}} />
    </Words.Provider>,
  );
  expect(out).not.toMatch(/[가-힣]/);
  expect(out).toContain("Try again");
  expect(html(new Problem(0), t)).not.toMatch(/[가-힣]/);
  expect(html(new Problem(403), t)).not.toMatch(/[가-힣]/);
});

test("B-10 429 대기 시간도 번역되고, 한국어는 그대로", () => {
  const e = new Problem(429, info("RATE_LIMITED", "x", { retry_after_s: 120 }));
  expect(html(e, english())).not.toMatch(/[가-힣]/);
  expect(html(e)).toContain("잠시 뒤에 다시 보내 주세요(2분 뒤)");
});

test("B-10 항목 사유(필드 오류)도 번역된다", () => {
  const e = new Problem(
    422,
    info("VALIDATION_FAILED", "x", { fields: [{ field: "text", reason: "contains_phone" }] }),
  );
  expect(html(e, english())).not.toMatch(/[가-힣]/);
});
