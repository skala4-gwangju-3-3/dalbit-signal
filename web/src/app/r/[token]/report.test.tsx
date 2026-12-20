import { expect, test, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

// 접수 중지 화면(Closed)은 늦게 받는 묶음이다. 그 묶음이 아직 없어도(여기서는 아무것도 그리지 않는 자리) 112·119 안내가 보여야 한다.
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("@/lib/resource", () => ({
  useResource: () => ({ data: { accepting: false, zone_name: "성수" }, error: undefined, refetch: () => {} }),
}));
import Report from "./report";

const cfg = { features: { i18n: true, reply_email: false }, text_max: 500 } as never;

test("R2R-09 접수 중지 구역: 늦게 받는 묶음이 없어도 112·119 안내가 첫 화면에 있다", () => {
  const html = renderToStaticMarkup(<Report token="t" initial={cfg} />);
  expect(html).toContain("tel:112");
  expect(html).toContain("tel:119");
  expect(html.match(/tel:112/g)).toHaveLength(1);
});
