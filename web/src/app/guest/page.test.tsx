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
  "역할을 고르지 않았거나 지원하지 않으면 다섯 카드를 표시한다 (%s)",
  (search) => {
    const html = render(search);
    expect(html).toContain('href="/#howto"');
    expect(html).toContain("사용법 영상 보기 — QR로 민원을 보내고");
    expect(html).not.toContain("/try");
    expect(html.match(/<button/g)).toHaveLength(4);
    for (const name of ["민원인", "가게 사장", "처리반", "운영", "지자체"])
      expect(html).toContain(name);
  },
);

test.each([
  ["merchant", "받은 민원을 열람하고 오늘 조치를 확인해요."],
  ["duty", "야간 생활민원 처리반이 가게 회신을 승인하고 근무표를 봐요."],
  ["ops", "상권 신호와 모든 민원을 한눈에 봐요."],
  ["gu", "24시간 안에 회신이 없는 민원을 넘겨받아요."],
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
