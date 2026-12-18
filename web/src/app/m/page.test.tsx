import { expect, test, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import fixtures from "@/mocks/fixtures.json";
import Page from "./page";

vi.mock("next/navigation", () => ({
  usePathname: () => "/m",
  useRouter: () => ({}),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

function renderShop(readOnly: boolean) {
  const client = new QueryClient();
  const files = fixtures.files as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  const me = files["me_merchant.json"];
  client.setQueryData(["me"], { ...me, read_only: readOnly });
  client.setQueryData(
    ["reports", me.user_id, { tab: "all" }],
    files["reports_list.json"],
  );
  // 미리 보기 항목은 직원에게도 비활성이므로 실제 미완료 조치로 확인한다.
  client.setQueryData(["actions", false], {
    ...files["actions_empty.json"],
    items: [{ ...files["action_done.json"], done_at: null }],
  });
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <Page />
    </QueryClientProvider>,
  );
  client.clear();
  return html;
}

test("가게 둘러보기는 민원 열람과 미리 보기만 허용하고 처리 버튼은 막는다", () => {
  const guest = renderShop(true);
  const staff = renderShop(false);
  for (const label of ["확인했어요", "열람 확인"]) {
    expect(guest).toMatch(
      new RegExp(`<button[^>]* disabled=""[^>]*>${label}</button>`),
    );
    expect(staff).toMatch(
      new RegExp(`<button(?![^>]*disabled)[^>]*>${label}</button>`),
    );
  }
  expect(guest).toMatch(
    /<button(?![^>]*disabled)[^>]*>노랑 신호일 때 미리 보기<\/button>/,
  );
  expect(guest).toMatch(/<button(?![^>]*disabled)[^>]*class="record"/);
});
