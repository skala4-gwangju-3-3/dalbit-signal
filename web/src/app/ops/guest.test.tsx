import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test, vi } from "vitest";
import { Detail } from "@/components/detail";
import { Staff } from "@/components/staff";
import type { S } from "@/lib/labels";
import fixtures from "@/mocks/fixtures.json";
import Dashboard from "./dashboard";
import PrintPage from "./print/qr/page";

vi.mock("next/navigation", () => ({
  usePathname: () => "/ops",
  useRouter: () => ({}),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

function render(role: "ops" | "gu") {
  const client = new QueryClient();
  const files = fixtures.files as Record<string, unknown>;
  const me = {
    ...(files["me_ops.json"] as S["Me"]),
    role,
    read_only: true,
    demo_mode: true,
  };
  const detail = files["report_detail.json"] as S["ReportDetail"];
  const report = {
    ...detail,
    events: ["demo_aged", "demo_reverted"].map((type) => ({
      ...detail.events[0],
      type,
    })),
    is_demo_case: true,
    demo_shift_min: 1200,
  };
  client.setQueryData(["me"], me);
  client.setQueryData(
    ["reports", me.user_id, { include_synthetic: true }],
    files["reports_list.json"],
  );
  client.setQueryData(["detail", report.id], report);
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <Dashboard nonce="" />
      <Staff allow={["gu", "ops"]}>
        {(user) => <Detail id={report.id} me={user} />}
      </Staff>
      <PrintPage />
    </QueryClientProvider>,
  );
  client.clear();
  return html;
}

test("지자체 둘러보기는 이관 목록으로 시작하고 처리·회신을 제공하지 않는다", () => {
  const html = render("gu");
  expect(html).toMatch(/aria-pressed="true"[^>]*>지자체 이관 1</);
  expect(html).not.toMatch(
    /열람 확인|조치 완료|회신 승인|분류 고치기|지자체 이관하기/,
  );
  expect(html).not.toContain('href="/ops/system"');
});

test("운영 둘러보기는 민원 코드·시간 도구·입력칸을 빼고 QR 예시만 보여 준다", () => {
  const html = render("ops");
  expect(html).toMatch(/aria-pressed="true"[^>]*>처리할 것 2</);
  expect(html).toContain('aria-label="회신 승인 · 보기 전용"');
  expect(html).toContain("표시할 처리 기록이 없어요.");
  expect(html).not.toMatch(
    /<textarea|class="code"|시간 이동|민원인 화면 열기|팀 기기|시험 자료 초기화/,
  );
  expect(html).toContain('aria-label="민원용 QR 예시"');
  expect(html).not.toMatch(/<canvas|href="\/(r\/|s\/|ops\/print\/qr)/);
});
