import { expect, test } from "vitest";
import { readFileSync } from "node:fs";

// 사이트는 Vercel 로그인 보호 뒤에 있다. 화면이 '로그인 없이'를 현재형으로 안내하면 안 된다.
const files = [
  "src/app/route.ts",
  "src/app/login/page.tsx",
  "src/app/guest/page.tsx",
  "public/guide.js",
  "src/app/signal/board.tsx",
  "src/components/why-live.tsx",
  "src/app/ops/print/qr/page.tsx",
];
const banned = [
  "로그인 없이",
  "로그인·전화번호 없이",
  "로그인은 필요 없어요",
  "심사위원",
  "본선 시연 상권입니다",
  "\"연결 확인\"",
];

for (const f of files)
  test(`B-03 ${f}에 현재형 '로그인 없이'·'심사위원' 안내가 없다`, () => {
    const text = readFileSync(f, "utf8");
    for (const b of banned) expect(text, b).not.toContain(b);
  });
