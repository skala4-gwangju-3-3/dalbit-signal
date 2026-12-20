import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { GET } from "./route";

const html = await GET().text();
const urls = [...html.matchAll(/(\/device\/[\w-]+\.webp)(\?v=(\w+))?/g)];

test("홈의 기기 그림 주소는 모두 ?v= 버전이 붙는다(1일+7일 캐시를 뚫으려면 주소가 바뀌어야 한다)", () => {
  expect(urls.length).toBeGreaterThanOrEqual(8);
  expect(urls.filter((m) => !m[3]).map((m) => m[0])).toEqual([]);
});

test("버전은 그림 파일 내용에서 나온다(그림을 바꾸면 주소도 자동으로 바뀐다)", () => {
  for (const [, path, , version] of urls) {
    const hash = createHash("sha256").update(readFileSync("public" + path)).digest("hex").slice(0, 8);
    expect(version, path).toBe(hash);
  }
});

test("preload 주소는 실제로 쓰는 첫 그림 주소와 글자까지 같다", () => {
  const preload = /<link rel="preload" as="image" href="([^"]+)"/.exec(html)![1];
  expect(html).toContain(`src="${preload}"`);
});
