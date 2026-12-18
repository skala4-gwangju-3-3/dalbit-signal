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
    expect(html).toContain('href="/try"');
    expect(html).toContain("연습 체험 — 실제 가게로 가지 않아요.");
    expect(html.match(/<button/g)).toHaveLength(4);
    for (const name of ["주민", "가게 사장", "당번", "상인회 운영", "자치구"])
      expect(html).toContain(name);
  },
);

test.each([
  ["merchant", "받은 신고를 열람하고 오늘 조치를 확인해요."],
  ["duty", "가게 회신을 승인하고 근무표를 봐요."],
  ["ops", "상권 신호와 모든 신고를 한눈에 봐요."],
  ["gu", "24시간 안에 회신이 없는 신고를 넘겨받아요."],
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
