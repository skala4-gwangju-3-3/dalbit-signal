import Queries from "@/components/queries";
import { Brand } from "@/components/ui/brand";
import Board from "./board";
import styles from "./signal.module.css";

export const metadata = { title: "오늘 밤 신호 · 달빛신호등" };

export default function Signal() {
  return (
    <>
      <Brand>
        <a href="/login">직원 로그인</a>
      </Brand>
      <main className={`wrap stack ${styles.page}`}>
        <div>
          <h1>오늘 밤 신호</h1>
          <p className="guide">
            서울시 실시간 인구 예측과 날씨로, 상권마다{" "}
            <span className="unit">저녁 6시부터 새벽 6시까지</span>{" "}
            <span className="unit">밤 불편 위험을 미리 계산합니다.</span>
          </p>
          <small>
            상권 칸은 그 시각 <span className="unit">점수가 가장 높은 구역의 값입니다.</span>
          </small>
        </div>
        <Queries>
          <Board />
        </Queries>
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
        <footer className="row">
          <a className="btn primary" href="/try">신고부터 회신까지 체험하기 →</a>
          {/* / serves a standalone HTML document, not an App Router page. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="foot" href="/">처음 화면</a>
        </footer>
      </main>
    </>
  );
}
