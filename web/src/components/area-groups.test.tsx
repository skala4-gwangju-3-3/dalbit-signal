import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { FirstReport } from "./staff";
import { Select } from "./ui/select";
import { WhyLive } from "./why-live";
import { areaGroups, areaOptions, areaSource } from "../lib/ops-labels";

const ids = ["seongsu-cafe", "kondae", "yj-kondae-mat", "yj-sangbong", "all"] as const;

test("상권 목록은 두 묶음에 제목·한 줄 설명·배경 표시를 붙이고 1기 꼬리표를 단다", () => {
  const html = renderToStaticMarkup(
    <Select label="상권" options={ids} labels={areaOptions} value="yj-kondae-mat" {...areaGroups(ids)} />,
  );
  expect(html).toContain("실시간 데이터 상권");
  expect(html).toContain("서울시 실시간 인구 자료가 있는 곳");
  expect(html).toContain("서울시 선정 6곳 · 옆 실시간 상권 자료로 계산");
  expect(html).toContain('data-tone="yj"');
  expect(html).toContain('data-tone="live"');
  expect(html).toContain("건대입구역 자료");
  expect(html).toContain("평소 패턴 · 실시간 아님");
  expect(html).toContain('class="tag"');
  expect(html).toContain(">1기<");
});

test("자료 종류 배지는 옆 상권과 평소 패턴을 구분한다", () => {
  expect(areaSource("yj-sadang1")).toBe("옆 상권 자료(사당역)");
  expect(areaSource("yj-sangbong")).toBe("평소 패턴 · 실시간 아님");
  expect(areaSource("kondae")).toBe("서울시 실시간 자료");
});

test("1기 빈 화면은 이유와 다음 행동을 보여 주고 다른 상권은 기존 문구를 쓴다", () => {
  const yj = renderToStaticMarkup(<FirstReport scope="yj-serosu" />);
  expect(yj).toContain("달빛야장 1기는 QR 안내판을 붙이기 전이라");
  expect(yj).toContain("실제 민원이 아직 없어요.");
  expect(yj).toContain("가상 민원으로 처리 흐름 보기 → 성수카페거리");
  expect(yj).toContain('href="/ops?area=seongsu-cafe"');
  expect(renderToStaticMarkup(<FirstReport scope="kondae" />)).toContain("QR 안내판을 붙이면 여기에 민원이 쌓입니다");
});

test("왜 있나 설명은 연결 표를 담는다", () => {
  const html = renderToStaticMarkup(<WhyLive />);
  expect(html).toContain("서비스 대상은 달빛야장입니다");
  expect(html).toContain("창동 신경제 중심지");
  expect(html).toContain("없음 · 평소 패턴(실시간 아님)");
});
