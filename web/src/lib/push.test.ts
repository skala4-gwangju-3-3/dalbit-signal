import { expect, test } from "vitest";
import { inApp, kakaoOpenExternal } from "./push";

test("앱 안 브라우저 UA를 알아본다", () => {
  for (const ua of [
    "iPhone KAKAOTALK 10.1",
    "Android NAVER(inapp; search; 1)",
    "Instagram 300",
    "[FBAN/FBIOS;FBAV/400]",
    "Line/13.0",
  ])
    expect(inApp(ua)).toBe(true);
  expect(inApp("Mozilla/5.0 (iPhone) Safari/604.1")).toBe(false);
  expect(inApp("Mozilla/5.0 (Linux; Android 14) Chrome/120")).toBe(false);
});

test("카카오톡만 바깥 열기 주소를 만든다", () => {
  expect(kakaoOpenExternal("KAKAOTALK", "https://x.kr/s/A?t=b&c")).toBe(
    "kakaotalk://web/openExternal?url=https%3A%2F%2Fx.kr%2Fs%2FA%3Ft%3Db%26c",
  );
  expect(kakaoOpenExternal("NAVER(inapp", "https://x.kr")).toBe("");
});
