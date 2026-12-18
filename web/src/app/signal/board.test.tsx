import { afterAll, beforeAll, expect, test, vi } from "vitest";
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

test("오늘 밤 민원 위험도는 상권 5곳을 계약 순서로, 저녁 6시부터 새벽 2시까지 9칸씩 그린다", async () => {
  const html = await render();
  expect(Array.from(html.matchAll(/data-area="([^"]+)"/g), (m) => m[1])).toEqual(ids);
  const names = ["성수카페거리", "건대입구역", "사당역", "가로수길", "창동 신경제 중심지"];
  html.split("<tbody").slice(1).forEach((row, i) => {
    expect(row).toContain(names[i]);
    expect(Array.from(row.matchAll(/aria-label="(\d+)시 초록 \d+\.\d"/g), (m) => +m[1]))
      .toEqual([18, 19, 20, 21, 22, 23, 0, 1, 2]);
  });
  expect(html).toContain("12월 18일 밤");
  expect(html).toContain("저녁 6시부터 새벽 2시까지");
  expect(html).toContain("자료 시각 21:30");
  expect(html).toContain("가져온 시각 21:40");
});

test.each([
  ["18:00", "지금"], ["23:59", "지금"], ["00:00", "지금"], ["02:59", "지금"],
  ["03:00", "새벽 2시"], ["05:59", "새벽 2시"],
  ["06:00", "저녁 6시"], ["17:59", "저녁 6시"],
])("한국 시각 %s에 받은 신호의 배지: %s 초록", async (time, label) => {
  const now = vi.spyOn(Date, "now").mockReturnValue(Date.parse(`2026-12-18T${time}:00+09:00`));
  try {
    const html = await render();
    const badges = Array.from(html.matchAll(/class="badge green">([^<]+)/g), (m) => m[1]);
    expect(badges).toEqual(ids.map(() => `${label} 초록`));
  } finally {
    now.mockRestore();
  }
});

test("이유는 구분점 사이를 한 조각씩 그리고 표 셀에는 원문 전체를 읽어 준다", async () => {
  const html = await render();
  const parts = ["금 21시 초록(31점)", "인구 &#x27;보통&#x27;", "주택가 한 블록", "소음 센서 1대 평균 51dB", "흐림 3℃"];
  const cell = html.match(/<td colSpan="10"[^>]*>.*?<\/td>/i)?.[0] ?? "";
  expect(cell).toContain(`aria-label="${parts.join(" · ")}"`);
  expect(cell).toContain('aria-hidden="true"');
  expect(cell.replace(/<[^>]*>/g, "")).toBe(parts.join(" · "));
  expect(Array.from(cell.matchAll(/<span[^>]*>([^<]+)<\/span>/g), (m) => m[1])).toEqual(parts);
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

test("01~02시 예측이 없으면 거짓 초록 대신 회색 '예측 없음' 칸과 이유를 보인다", async () => {
  const html = await render({ "seongsu-cafe": "noforecast" });
  const row = html.split("<tbody")[1];
  expect(Array.from(row.matchAll(/aria-label="(\d+)시 초록 \d+\.\d"/g), (m) => +m[1]))
    .toEqual([18, 19, 20, 21, 22, 23, 0]);
  expect(Array.from(row.matchAll(/aria-label="(\d+)시 예측 없음"/g), (m) => +m[1])).toEqual([1, 2]);
  expect(row.match(/<span>예측<\/span><b>없음<\/b>/g)).toHaveLength(2);
  expect(html).toContain("회색 칸은 서울시 인구 예측이 아직 없는 시각입니다.");
  expect((await render())).not.toContain("회색 칸은");
});

test("표 위에 색 범례를 두고 지금 시각 칸만 표시하며 전부 초록이면 한 줄로 알린다", async () => {
  const now = vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-12-18T21:30:00+09:00"));
  try {
    const html = await render();
    expect(html.indexOf("색 범례")).toBeLessThan(html.indexOf("<table"));
    for (const text of ["40 미만", "40 이상", "70 이상", "자료 없음 · 평소 패턴"]) expect(html).toContain(text);
    expect(html.match(/aria-current="time"/g)).toHaveLength(5);
    expect(html.match(/aria-label="21시 초록[^>]*aria-current="time"/g)).toHaveLength(5);
    expect(html).toContain("오늘 밤은 모두 초록 — 노랑·빨강이면 상생지원단에 할 일이 갑니다");
  } finally {
    now.mockRestore();
  }
});

test("낮 시각에는 지금 칸을 표시하지 않는다", async () => {
  const now = vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-12-18T14:00:00+09:00"));
  try {
    expect(await render()).not.toContain('aria-current="time"');
  } finally {
    now.mockRestore();
  }
});

test("03~05시에는 02시 칸을 '지금'으로 강조하지 않고 새벽 2시까지라고 한 줄로 알린다", async () => {
  for (const [time, shown] of [["01:30", false], ["02:59", false], ["03:00", true], ["05:59", true], ["14:00", false]] as const) {
    const now = vi.spyOn(Date, "now").mockReturnValue(Date.parse(`2026-12-18T${time}:00+09:00`));
    try {
      const html = await render();
      expect(html.includes("오늘 밤 민원 위험도는 새벽 2시까지예요")).toBe(shown);
      if (shown) expect(html).not.toContain('aria-current="time"');
    } finally {
      now.mockRestore();
    }
  }
});
