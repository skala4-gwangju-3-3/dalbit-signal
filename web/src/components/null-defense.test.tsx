import { expect, test, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import fixtures from "../mocks/fixtures.json";
import { Problem } from "../lib/api/client";
import type { S } from "../lib/labels";
import { Staff } from "./staff";
import { Detail } from "./detail";
import { ErrorState } from "./ui";

vi.mock("next/navigation", () => ({ usePathname: () => "/ops" }));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

const files = fixtures.files as Record<string, unknown>;
const base = files["report_detail.json"] as S["ReportDetail"];

// API 2차 변경 뒤 모양: 글·요약은 null, 이벤트 detail은 지워지거나 누락.
function render(me: S["Me"], report: Record<string, unknown>) {
  const client = new QueryClient();
  client.setQueryData(["me"], me);
  client.setQueryData(["detail", base.id], report);
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <Staff allow={["ops", "duty", "merchant"]}>
        {(user) => <Detail id={base.id} me={user} />}
      </Staff>
    </QueryClientProvider>,
  );
  client.clear();
  return html;
}
const stripped = (extra: Record<string, unknown> = {}) => ({
  ...base,
  text_masked: null,
  summary_ko: null,
  events: base.events.map((e) => {
    const { detail, ...rest } = e;
    void detail;
    return rest;
  }),
  ...extra,
});

test("둘러보기: 글·요약이 null이고 이벤트 detail이 없어도 그려진다(빈 글 상자 없음)", () => {
  const me = { ...(files["me_ops.json"] as S["Me"]), read_only: true };
  const html = render(me, stripped());
  expect(html).toContain("민원");
  expect(html).not.toContain("null");
  expect(html).not.toContain("undefined");
  expect(html).not.toContain('<div class="excerpt"></div>');
});

test("가게: 가려진 값(null)과 detail 누락도 견딘다", () => {
  const me = files["me_merchant.json"] as S["Me"];
  const html = render(me, stripped({ is_flagged: true }));
  expect(html).toContain("상생지원단이 확인 중입니다");
  expect(html).not.toContain("undefined");
});

test("직원 범위 밖 상세는 404를 받아도 오류 화면이 그려진다", () => {
  const html = renderToStaticMarkup(<ErrorState error={new Problem(404)} />);
  expect(html.length).toBeGreaterThan(0);
  expect(html).not.toContain("undefined");
});
