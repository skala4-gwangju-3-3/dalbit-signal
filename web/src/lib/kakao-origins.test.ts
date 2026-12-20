import { expect, test } from "vitest";
import { kakaoOriginAllowed, kakaoOrigins } from "./kakao-origins";

test("기본 허용 출처는 3000번 로컬과 운영 주소", () => {
  expect(kakaoOrigins(undefined)).toEqual(["http://localhost:3000", "https://dalbit-signal.vercel.app"]);
  expect(kakaoOrigins("")).toEqual(kakaoOrigins(undefined));
});

test("환경 변수로 받은 출처(쉼표 구분)를 더하고, 형식이 틀린 항목은 버린다", () => {
  const list = kakaoOrigins(" http://localhost:3971 ,https://x.example/path,not a url,javascript:alert(1),");
  expect(list).toContain("http://localhost:3971");
  expect(list).toContain("https://x.example");
  expect(list).toHaveLength(4);
  expect(list.some((o) => o.includes("javascript"))).toBe(false);
});

test("허용 목록에 있는 출처만 지도를 연다", () => {
  expect(kakaoOriginAllowed("http://localhost:3971", "http://localhost:3971")).toBe(true);
  expect(kakaoOriginAllowed("http://localhost:3971", undefined)).toBe(false);
  expect(kakaoOriginAllowed("http://localhost:3000", undefined)).toBe(true);
  expect(kakaoOriginAllowed("http://127.0.0.1:3971", "http://localhost:3971")).toBe(false);
});
