"use client";

import { useId } from "react";
import { areas, yajangSources, type YajangId } from "../lib/ops-labels";
import "./why-live.css";

const rows = (Object.keys(yajangSources) as YajangId[]).map((id) => ({
  id,
  name: areas[id],
  from: yajangSources[id],
}));

// 왜 실시간 데이터 상권이 있나. 운영·신호는 ⓘ 말풍선, 데이터 출처 화면은 펼친 설명으로 쓴다.
function Explain() {
  return (
    <>
      <p className="why-lead">
        <strong>서비스 대상은 달빛야장, 자료는 옆 상권에서 빌려 와요</strong>
      </p>
      <div className="why-group">
        <p>서비스 대상은 달빛야장입니다.</p>
        <p>
          그런데 서울시는 실시간 인구를 ‘서울 주요 121장소’에만 공개하고,
          달빛야장 1기 6곳은 그 밖에 있습니다.
        </p>
        <p>
          그래서 1기 바로 옆에 있는 실시간 상권 5곳의 실제 인구 자료로 신호를
          계산합니다.
        </p>
      </div>
      <div className="why-group">
        <p>성수카페거리는 본선 시연 때 쓴 상권이었어요.</p>
        <p>
          1기 상봉은 가까운 121장소가 없어, 같은 요일의 평소 패턴을 설명에만
          쓰고 위험도 계산에서는 뺍니다<span style={{ whiteSpace: "nowrap" }}>(실시간 아님).</span>
        </p>
      </div>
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
    </>
  );
}

export function WhyLive({ question = false }: { question?: boolean }) {
  if (question) {
    return (
      <section className="why-live" aria-label="왜 달빛야장이 아닌 상권도 있나요?">
        <h2>왜 달빛야장이 아닌 상권도 있나요?</h2>
        <Explain />
      </section>
    );
  }
  return <WhyPop />;
}

// ⓘ 말풍선. 바깥 누르기·Esc 닫기는 components/help-close.tsx가 모든 details.help에 공통 적용한다.
function WhyPop() {
  const bodyId = useId();
  return (
    <details className="help why-pop">
      <summary aria-label="자료 출처 안내" aria-expanded="false" aria-controls={bodyId}>
        ⓘ
      </summary>
      <div className="why-body" id={bodyId}>
        <Explain />
      </div>
    </details>
  );
}
