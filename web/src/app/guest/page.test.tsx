import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { useSearchParams } from "next/navigation";
import { expect, test, vi } from "vitest";
import { GuestBar } from "@/components/ui/guest-bar";
import { GuestSession } from "@/components/ui";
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
    expect(html.match(/<button/g)).toHaveLength(2);
    for (const name of ["민원인", "상생지원단", "운영"])
      expect(html).toContain(name);
    expect(html).not.toContain("지자체</strong>");
    expect(html).toContain("상생지원단이 하는 일과 함께 근무표, 시연\u00a0관리, 지자체\u00a0이관\u00a0목록을 봐요.");
  },
);

test.each([
  ["duty", "맡은 가게의 민원을 확인하고 회신을 승인·지자체 이관해요."],
  ["ops", "상생지원단이 하는 일과 함께 근무표, 시연\u00a0관리, 지자체\u00a0이관\u00a0목록을 봐요."],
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

test("역할을 고르기 전 안내는 아직 없는 '위쪽 띠'를 가리키지 않는다", () => {
  const text = render("").replace(/<[^>]+>/g, "").replace(/\u00a0/g, " ");
  expect(text).not.toMatch(/(?<!고르면 )위쪽 띠에서/);
  expect(text).toContain("역할을 고르면 위쪽 띠에서");
});
