import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setupServer } from "msw/node";
import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, beforeAll, expect, test } from "vitest";
import { Problem } from "../../lib/api/client";
import { keys } from "../../lib/labels";
import { areas, yajangSources } from "../../lib/ops-labels";
import { handlers } from "../../mocks/handlers";
import Board from "./board";
import Signal from "./page";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterAll(() => server.close());

async function render(mock: string, errors: Record<string, number> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } });
  await Promise.all(keys(areas).map((area) => client.prefetchQuery({
    queryKey: ["publicSignal", area],
    queryFn: async () => {
      if (errors[area]) throw new Problem(errors[area]);
      const response = await fetch(`http://localhost/api/v1/public/signal?area=${area}&mock=${mock}`);
      if (!response.ok) throw new Problem(response.status);
      return response.json();
    },
  })));
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><Board /></QueryClientProvider>);
  client.clear();
  return html;
}

test("달빛야장 여섯 곳으로 바로 가고 그 뒤에 기존 상권 다섯 곳을 표시한다", async () => {
  const html = await render("yajang");
  expect(html).toContain("서울 달빛야장 1기 6곳 (2026년 9월 선정)");
  expect(html).toContain("실시간 데이터 상권 5곳");
  expect(Array.from(html.matchAll(/data-area="([^"]+)"/g), (m) => m[1])).toEqual([
    "yj-kondae-mat", "yj-sadang-orak", "yj-sadang1", "yj-serosu", "yj-changdong-st", "yj-sangbong",
    "seongsu-cafe", "kondae", "sadang", "garosu", "changdong",
  ]);
  for (const id of keys(yajangSources)) {
    expect(html).toContain(`href="#${id}">${areas[id]}</a>`);
    const row = html.split(`data-area="${id}"`)[1].split("</tbody>")[0];
    expect(row).toContain(`id="${id}"`);
    expect(row.match(/<td aria-label=/g)).toHaveLength(12);
    if (id === "yj-sangbong") {
      expect(row).toContain('data-mode="pattern"');
      expect(row).toContain("평소 패턴 · 실시간 아님");
      expect(row).toContain("가까운 유동인구 센서도 없어요");
      expect(row).toContain("서울 생활인구(OA-23016)");
      expect(row).toContain("2026년 11월분, 12/06 수집");
      expect(row).not.toMatch(/지금/);
    } else {
      expect(row).toContain(`실시간 · ${yajangSources[id]} 자료`);
      expect(row).toContain("서울시는 골목 단위 실시간 인구를 주지 않아요.");
    }
  }
  expect(html.match(/실시간 · 사당역 자료/g)).toHaveLength(2);
  expect(html.split("실시간 데이터 상권 5곳").at(-1)).not.toMatch(/실시간 ·|평소 패턴/);
});

test("꺼진 야장은 제목과 오류 없이 숨기고 정적 대응표는 항상 남긴다", async () => {
  const html = await render("default");
  expect(html.match(/data-area=/g)).toHaveLength(5);
  expect(html).not.toMatch(/달빛야장|기준 상권|다시 시도/);
  const page = renderToStaticMarkup(<Signal />);
  const table = page.split('aria-label="달빛야장별 인구 기준"')[1];
  expect(table.match(/scope="row"/g)).toHaveLength(6);
  expect(table.match(/사당역/g)).toHaveLength(2);
  expect(table).toContain("실시간 인구 장소 없음");
});

test("숨겨진 야장만 빼고 일시 오류는 해당 행에서 다시 시도한다", async () => {
  const html = await render("yajang", { "yj-serosu": 404, "yj-changdong-st": 422, "yj-sadang1": 500 });
  expect(html).not.toMatch(/yj-serosu|yj-changdong-st/);
  expect(html).toContain('aria-label="사당1동 다시 시도"');
  expect(html.match(/data-area=/g)).toHaveLength(9);
});
