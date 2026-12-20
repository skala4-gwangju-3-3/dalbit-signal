import { expect, test } from "vitest";
// @ts-expect-error 순수 .mjs 도구라 타입 선언이 없다.
import { homeScriptIssues } from "../../scripts/analyze-home.mjs";

const page = (body: string) => `<!doctype html><body>${body}</body>`;

test("홈은 같은 출처의 정적 파일 스크립트만 허용한다", () => {
  expect(
    homeScriptIssues(
      page('<script defer src="/home-device.js?v=1"></script><script src="/howto.js" defer></script>'),
    ),
  ).toEqual([]);
});

test("인라인 스크립트, Next 번들, 외부 스크립트는 막는다", () => {
  expect(homeScriptIssues(page("<script>alert(1)</script>"))).toHaveLength(1);
  expect(homeScriptIssues(page('<script nonce="x">1</script>'))).toHaveLength(1);
  expect(homeScriptIssues(page('<script src="/_next/static/chunks/a.js"></script>'))).toHaveLength(1);
  expect(homeScriptIssues(page('<script src="https://cdn.example/a.js"></script>'))).toHaveLength(1);
  expect(homeScriptIssues(page('<script src="//cdn.example/a.js"></script>'))).toHaveLength(1);
});

test("스크립트가 없으면 통과", () => {
  expect(homeScriptIssues(page("<p>hi</p>"))).toEqual([]);
});
