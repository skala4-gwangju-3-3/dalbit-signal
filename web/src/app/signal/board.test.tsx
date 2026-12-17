import { afterAll, beforeAll, expect, test } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setupServer } from "msw/node";
import { handlers } from "../../mocks/handlers";
import Board from "./board";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterAll(() => server.close());
const ids = ["seongsu-cafe", "kondae", "sadang", "garosu", "changdong"];

// Seed the same query cache the browser fills, including rejected requests.
async function render(scenarios: Record<string, string> = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, retryOnMount: false } },
  });
  await Promise.all(ids.map((area) => client.prefetchQuery({
    queryKey: ["publicSignal", area],
    queryFn: async () => {
      const query = new URLSearchParams({ area, mock: scenarios[area] ?? "default" });
      const response = await fetch(`http://localhost/api/v1/public/signal?${query}`);
      if (!response.ok) throw Error(String(response.status));
      return response.json();
    },
  })));
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}><Board /></QueryClientProvider>,
  );
  client.clear();
  return html;
}

test("오늘 밤 신호는 상권 5곳을 계약 순서로, 저녁부터 새벽까지 9칸씩 그린다", async () => {
  const html = await render();
  expect(Array.from(html.matchAll(/data-area="([^"]+)"/g), (m) => m[1])).toEqual(ids);
  const names = ["성수카페거리", "건대입구역", "사당역", "가로수길", "창동 신경제 중심지"];
  html.split("<tbody").slice(1).forEach((row, i) => {
    expect(row).toContain(names[i]);
    expect(Array.from(row.matchAll(/aria-label="(\d+)시 초록 \d+\.\d"/g), (m) => +m[1]))
      .toEqual([18, 19, 20, 21, 22, 23, 0, 1, 2]);
  });
  expect(html).toContain("12월 18일 밤");
  expect(html).toContain("자료 시각 21:10");
  expect(html).toContain("가져온 시각 21:35");
});

test("사당역 조회만 실패하면 네 상권은 유지하고 사당역만 다시 시도한다", async () => {
  const html = await render({ sadang: "error" });
  expect(html.match(/불러오지 못했어요/g)).toHaveLength(1);
  expect(html).toContain('aria-label="사당역 다시 시도"');
  expect(html.match(/<td aria-label=/g)).toHaveLength(36);
});

test("빈 시간표는 점수 대신 자료 없음, 지연과 재생은 각각 표시한다", async () => {
  const html = await render({ kondae: "empty", garosu: "stale", changdong: "replay" });
  expect(html).toContain("자료 없음");
  expect(html).toContain("직전 수집분 사용");
  expect(html).toContain("재생 자료");
  expect(html.match(/<td aria-label=/g)).toHaveLength(36);
});
