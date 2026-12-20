import { expect, test } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Problem } from "../lib/api/client";
import { translate } from "../lib/messages";
import { ErrorState, isClosedZone } from "./ui";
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

test("R2R-02 서버가 준 한국어 문구는 외국어 화면에서 번역 문구로 바뀐다", () => {
  const t = english();
  // 서버(api/app/core/errors.py)의 실제 기본 문구들.
  const cases: [number, string, string][] = [
    [409, "CONFLICT_STATE", "지금 상태에서는 할 수 없는 작업이에요."],
    [409, "CONFLICT_STATE", "지금은 이 구역에서 민원을 받지 않아요."],
    [422, "VALIDATION_FAILED", "입력을 확인해 주세요."],
    [404, "NOT_FOUND", "찾을 수 없어요."],
    [404, "INVALID_QR", "QR 코드가 올바르지 않아요. 다시 찍어 주세요."],
    [400, "IDEMPOTENCY_MISMATCH", "같은 요청 키로 다른 내용을 보낼 수 없어요."],
  ];
  for (const [status, code, message] of cases) {
    const out = html(new Problem(status, info(code, message)), t);
    expect(out, `${status} ${code}`).not.toMatch(/[가-힣]/);
    expect(out).toContain("<strong>");
  }
});

test("R2R-02 한국어 화면에서는 서버 문구를 그대로 쓴다", () => {
  expect(html(new Problem(422, info("VALIDATION_FAILED", "입력을 확인해 주세요.")))).toContain("입력을 확인해 주세요.");
  expect(html(new Problem(409, info("CONFLICT_STATE", "지금은 쉬는 구역이에요.")))).toContain("지금은 쉬는 구역이에요.");
});

// V2-04: 서버(public_reports.py)의 실제 409 문구. 같은 CONFLICT_STATE 코드라 문구로 구분한다.
const closedZone = "지금은 민원을 받지 않는 구역이에요.";
const needReply = "회신이 온 뒤에 남길 수 있어요.";
test("V2-04 접수 중지 409는 외국어 화면에서 '이 구역은 받지 않는다'는 번역 문구로 나온다", () => {
  for (const l of ["en", "zh", "ja"]) {
    const w = translate(l);
    const out = html(new Problem(409, info("CONFLICT_STATE", closedZone)), (s) => w[s] ?? s);
    expect(out, l).toContain(w["지금은 이 구역에서 민원을 받지 않습니다"]);
    expect(out, l).not.toMatch(/[가-힣]/);
  }
  expect(html(new Problem(409, info("CONFLICT_STATE", closedZone)), english())).not.toMatch(/try again/i);
});
test("V2-04 만족도 409(회신 전)도 번역 문구로 나온다", () => {
  for (const l of ["en", "zh", "ja"]) {
    const w = translate(l);
    const out = html(new Problem(409, info("CONFLICT_STATE", needReply)), (s) => w[s] ?? s);
    expect(out, l).toContain(w["회신이 온 뒤에 남길 수 있어요"]);
    expect(out, l).not.toMatch(/[가-힣]/);
  }
  expect(html(new Problem(409, info("CONFLICT_STATE", needReply)), english())).not.toMatch(/try again/i);
});
test("V2-04 isClosedZone: 접수 중지 409만 true", () => {
  expect(isClosedZone(new Problem(409, info("CONFLICT_STATE", closedZone)))).toBe(true);
  expect(isClosedZone(new Problem(409, info("CONFLICT_STATE", needReply)))).toBe(false);
  expect(isClosedZone(new Problem(500, info("INTERNAL", closedZone)))).toBe(false);
  expect(isClosedZone("x")).toBe(false);
});
