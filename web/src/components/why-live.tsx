import { areas, yajangSources, type YajangId } from "../lib/ops-labels";

const rows = (Object.keys(yajangSources) as YajangId[]).map((id) => ({
  id,
  name: areas[id],
  from: yajangSources[id],
}));

// 왜 실시간 데이터 상권이 있나. 운영·신호·데이터 출처 화면이 같은 문단을 쓴다.
export function WhyLive({
  question = false,
  open = false,
}: {
  question?: boolean;
  open?: boolean;
}) {
  const title = question
    ? "왜 달빛야장이 아닌 상권도 있나요?"
    : "왜 ‘실시간 데이터 상권’이 따로 있나요?";
  return (
    <details className="why-live" open={open || undefined}>
      <summary>
        <span aria-hidden="true" className="why-i">ⓘ</span>
        {title}
        {!question && (
          <small>서비스 대상은 달빛야장, 자료는 옆 상권에서 빌려 와요</small>
        )}
      </summary>
      <div className="why-body">
        <p>
          서비스 대상은 달빛야장입니다. 그런데 서울시는 실시간 인구를 ‘서울
          주요 121장소’에만 공개하고, 달빛야장 1기 6곳은 그 밖에 있습니다.
          그래서 1기 바로 옆에 있는 실시간 상권 5곳의 실제 인구 자료로 신호를
          계산합니다.
        </p>
        <p>
          성수카페거리는 본선 시연 상권입니다. 1기 상봉은 가까운 121장소가
          없어, 같은 요일의 평소 패턴을 설명에만 쓰고 신호 계산에서는
          뺍니다(실시간 아님).
        </p>
        <table>
          <thead>
            <tr>
              <th scope="col">달빛야장 1기</th>
              <th scope="col">자료를 빌려 오는 상권</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <th scope="row">{r.name}</th>
                <td>{r.from ?? "없음 · 평소 패턴(실시간 아님)"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
