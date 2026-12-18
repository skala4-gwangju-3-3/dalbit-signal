import Queries from "@/components/queries";
import { Brand } from "@/components/ui/brand";
import { keys } from "@/lib/labels";
import { areas, yajangSources } from "@/lib/ops-labels";
import Guide from "@/components/guide";
import { publicGuide } from "@/components/guide-text";
import Board from "./board";
import { PatternSource } from "./pattern-source";
import styles from "./signal.module.css";

export const metadata = { title: "오늘 밤 신호 · 달빛신호등" };

export default function Signal() {
  return (
    <>
      <Guide text={publicGuide.signal} />
      <Brand>
        <a href="/login">직원 로그인</a>
      </Brand>
      <main className={`wrap stack ${styles.page}`}>
        <Queries>
          <Board />
        </Queries>
        <p className="guide">
          <a href="/guest?role=ops&to=signal">겨울엔 모두 초록이에요. 운영 화면에서 따뜻한 금요일 밤(붐빔·20℃) 가정으로 보기 →</a>{" "}
          <span className="unit">가정값 · 실제 예보 아님</span>
        </p>
        <small className="guide">
          <span className="unit">소음: 11월 같은 시간대 평균 · 실시간 아님.</span>{" "}
          <span className="unit">실시간 소음 API 연결 전이라</span>{" "}
          <span className="unit">지난달 평균을 씁니다.</span>
        </small>
        <div className={`card ${styles.rules}`}>
          <p>
            <strong>
              점수 = (인구 0.5 + <span className="unit">주거 근접 0.3</span>{" "}
              <span className="unit">+ 소음 0.2) × 날씨 계수</span>
            </strong>
          </p>
          <p>
            40점 이상 노랑, 70점 이상 빨강. <span className="unit">밤 11시부터는</span>{" "}
            주거 근접에 1.2를 곱합니다.
          </p>
          <p>
            날씨 계수: 비·눈이 오거나 강수확률 60% 이상이면 0.3,{" "}
            <span className="unit">5℃ 미만 0.5,</span>{" "}
            <span className="unit">5~10℃ 0.8,</span>{" "}
            <span className="unit">그 밖 1.0.</span> 추운 밤에는 점수가 낮게 나옵니다.
          </p>
          <p>
            소음 센서가 없는 구역은 소음을 빼고{" "}
            <span className="unit">인구·주거 비중을 다시 나눕니다.</span>{" "}
            <span className="unit">인구 예측이 없는 시각은</span>{" "}
            <span className="unit">모아 둔 같은 요일·시각 기록을 씁니다.</span>
          </p>
          <p>
            <span className="unit">오후 3시에 고정한 예보가</span>{" "}
            <span className="unit">노랑·빨강이면</span>{" "}
            <span className="unit">주택가와 맞닿은 가게에</span>{" "}
            <span className="unit">장사 전 할 일(예:</span>{" "}
            <span className="unit">야외석 22시 정리,</span>{" "}
            <span className="unit">통행로 확보 확인)이 갑니다.</span>{" "}
            <span className="unit">이 화면은 지금 다시 계산한 값이라</span>{" "}
            <span className="unit">예보와 다를 수 있습니다.</span>
          </p>
          <a className="foot" href="/about/data">쓰는 데이터와 출처 보기 →</a>
        </div>
        <details className={styles.reference}>
          <summary><h2 className={styles.heading}>달빛야장별 인구 기준</h2></summary>
          <table aria-label="달빛야장별 인구 기준">
            <thead>
              <tr>
                <th scope="col">달빛야장 1기 6곳</th>
                <th scope="col">인구 기준</th>
                <th scope="col">표시 방식</th>
              </tr>
            </thead>
            <tbody>
              {keys(yajangSources).map((id) => {
                const source = yajangSources[id];
                return (
                  <tr key={id}>
                    <th scope="row">{areas[id]}</th>
                    <td>{source ?? "11월 생활인구"}</td>
                    <td>{source ? (
                      <><span className="unit">실시간 ·</span> <span className="unit">인근 장소 자료</span></>
                    ) : (
                      <>평소 패턴<span className={styles.limit}>(실시간 인구 장소 없음)</span></>
                    )}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <PatternSource />
        </details>
        <footer className="row">
          <a className="btn primary" href="/try">민원부터 회신까지 체험하기 →</a>
          {/* / serves a standalone HTML document, not an App Router page. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="foot" href="/">처음 화면</a>
        </footer>
      </main>
    </>
  );
}
