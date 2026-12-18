import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test, vi } from "vitest";
import fixtures from "../mocks/fixtures.json";
import type { S } from "../lib/labels";
import Guide from "./guide";
import { publicGuide, staffGuide } from "./guide-text";
import { Staff } from "./staff";

vi.mock("next/navigation", () => ({ usePathname: () => "/ops" }));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

function staff(readOnly: boolean, role: S["Role"] = "ops") {
  const client = new QueryClient();
  const me = (fixtures.files as Record<string, unknown>)[
    "me_ops.json"
  ] as S["Me"];
  client.setQueryData(["me"], { ...me, role, read_only: readOnly });
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <Staff allow={["ops", "gu", "duty", "merchant"]}>{() => <main />}</Staff>
    </QueryClientProvider>,
  );
  client.clear();
  return html;
}

test("안내 버튼은 닫힌 채로 시작하고 창을 미리 그리지 않는다", () => {
  const html = renderToStaticMarkup(<Guide text={publicGuide.signal} />);
  expect(html).toContain('aria-label="둘러보기 안내"');
  expect(html).toContain('aria-expanded="false"');
  expect(html).not.toContain('role="dialog"');
  expect(html).not.toContain("/try");
  expect(html).not.toContain("3분 체험");
});

test("둘러보기(게스트) 직원 화면에만 안내 버튼이 있다", () => {
  expect(staff(true)).toContain('aria-label="둘러보기 안내"');
  expect(staff(false)).not.toContain("둘러보기 안내");
});

test("직원 화면 문구는 역할과 보기 전용을 알려 준다", () => {
  const gu = staffGuide("/ops", "gu").lines.join(" ");
  expect(gu).toContain("지자체");
  expect(gu).toContain("24시간 안에 회신이 없는 민원");
  expect(gu).toContain("보기 전용");
  expect(staffGuide("/m", "duty").lines[1]).toBe(
    "야간 생활민원 처리반이 가게 회신을 승인하고 근무표를 봐요.",
  );
  expect(staffGuide("/ops/duty", "ops").lines[1]).toContain("근무표");
});
