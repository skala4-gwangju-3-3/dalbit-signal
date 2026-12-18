import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { useSearchParams } from "next/navigation";
import { expect, test, vi } from "vitest";
import { GuestBar, GuestSession } from "@/components/ui";
import Guest from "./page";

vi.mock("next/navigation", () => ({ useSearchParams: vi.fn(), usePathname: () => "/guest" }));

function render(search: string) {
  vi.mocked(useSearchParams).mockReturnValue(
    new URLSearchParams(search) as ReturnType<typeof useSearchParams>,
  );
  return renderToStaticMarkup(<Guest />);
}

test.each(["", "role=resident", "role=constructor"])(
  "역할을 고르지 않았거나 지원하지 않으면 네 카드를 표시한다 (%s)",
  (search) => {
    const html = render(search);
    expect(html).toContain('href="/#howto"');
    expect(html).toContain("사용법 영상 보기 — QR로 민원을 보내고");
    expect(html).not.toContain("/try");
    expect(html.match(/<button/g)).toHaveLength(3);
    for (const name of ["민원인", "가게 사장", "처리반", "운영"])
      expect(html).toContain(name);
    expect(html).not.toContain("지자체</strong>");
    expect(html).toContain("상권 현황·근무표와 지자체 이관 목록까지 봐요.");
  },
);

test.each([
  ["merchant", "받은 민원을 열람하고 오늘 조치를 확인해요."],
  ["duty", "야간 생활민원 처리반이 가게 회신을 승인하고 근무표를 봐요."],
  ["ops", "상권 현황·근무표와 지자체 이관 목록까지 봐요."],
])("%s 바로 가기는 첫 HTML부터 안내를 띄우고 세션 역할을 설명한다", (role, description) => {
  const html = render(`role=${role}`);
  expect(html).toContain("열고 있어요…");
  expect(html).not.toContain("<button");

  const client = new QueryClient();
  client.setQueryData(["me"], { role, read_only: true });
  const bar = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <GuestSession.Provider value={{ busy: false, logout: vi.fn() }}>
        <GuestBar />
      </GuestSession.Provider>
    </QueryClientProvider>,
  );
  client.clear();
  expect(bar).toContain(description);
  expect(bar).toContain("역할 바꾸기");
});

test("옛 링크 role=gu는 운영 둘러보기로 이어진다(카드 없이 열고 있어요)", () => {
  const html = render("role=gu");
  expect(html).toContain("열고 있어요…");
  expect(html).not.toContain("<button");
});
