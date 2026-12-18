"use client";
import { Fragment } from "react";
import { useQueries, type UseQueryResult } from "@tanstack/react-query";
import { api, Problem, result } from "../../lib/api/client";
import { fresh, keys, level, type S } from "../../lib/labels";
import { areas, isYajang } from "../../lib/ops-labels";
import { clock } from "../../lib/time";
import { PatternSource } from "./pattern-source";
import styles from "./signal.module.css";

type Signal = S["PublicSignal"];
const hours = [18, 19, 20, 21, 22, 23, 0, 1, 2];
const seoulHour = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Seoul",
  hour: "numeric",
  hourCycle: "h23",
});

// level_now is a snapshot. Use its query receipt time, not the render clock.
function badgeTime(updatedAt: number) {
  const hour = Number(seoulHour.format(updatedAt));
  if (hours.includes(hour)) return "지금";
  return hour < 6 ? "2시" : "저녁 6시";
}

const ids = keys(areas);
const queries = ids.map((area) => ({
  queryKey: ["publicSignal", area],
  queryFn: () => result(api.GET("/api/v1/public/signal", { params: { query: { area } } })),
}));

function Times({ signals }: { signals: Signal[] }) {
  function latest(key: "date" | "data_time" | "fetched_at") {
    return signals.reduce<string | null>((last, signal) => {
      const value = signal[key];
      return value && (!last || Date.parse(value) > Date.parse(last)) ? value : last;
    }, null);
  }
  const date = latest("date");
  if (!date) return null;
  const [, month, day] = date.split("-").map(Number);
  return (
    <p className={styles.times}>
      <strong className="unit">{month}월 {day}일 밤</strong> ·{" "}
      <span className="unit">자료 시각 {clock(latest("data_time"))}</span> ·{" "}
      <span className="unit">가져온 시각 {clock(latest("fetched_at"))}</span>
    </p>
  );
}

function Reason({ text }: { text: string }) {
  const parts = text.split(" · ");
  return (
    <td colSpan={hours.length + 1} className={styles.reason} aria-label={text}>
      <span aria-hidden="true">
        {parts.map((part, i) => (
          <Fragment key={i}>
            {i > 0 && " "}
            <span className={styles.part}>
              <span>{part}</span>{i < parts.length - 1 && " ·"}
            </span>
          </Fragment>
        ))}
      </span>
    </td>
  );
}

type Row = { id: S["AreaId"]; query: UseQueryResult<Signal> };

function Area({ id, query }: Row) {
  const { isError, refetch } = query;
  const data = isError ? undefined : query.data;
  const name = isYajang(id)
    ? areas[id]
    : data?.area_name ?? (id === "changdong" ? "창동 신경제 중심지" : areas[id]);
  const ready = data && data.hours.length > 0;
  const pattern = data?.pop_mode === "pattern";
  const source = pattern ? "평소 패턴 · 실시간 아님" : data?.pop_mode === "borrowed"
    ? `실시간 · ${data.pop_source_name ?? "인근 장소"} 값` : null;
  const showFreshness = data && data.freshness !== "fresh" &&
    (data.freshness !== "missing" || (ready && !pattern));
  return (
    <tbody data-area={id} data-mode={data?.pop_mode} id={id} tabIndex={isYajang(id) ? -1 : undefined}>
      <tr>
        <th scope="row">
          <div className={styles.name}>
            {name}
            {ready && (
              <span className={`badge ${data.level_now}`}>
                {pattern ? "평소" : badgeTime(query.dataUpdatedAt)} {level[data.level_now]}
              </span>
            )}
            {showFreshness && (
              <span className="badge warning">
                {data.freshness === "stale" ? "직전 수집분 사용" : fresh[data.freshness]}
              </span>
            )}
            {source && <span className={`badge ${styles.source}`}>{source}</span>}
          </div>
        </th>
        {ready ? hours.map((hour) => {
          const cell = data.hours.find((entry) => entry.hour === hour);
          const score = cell?.score.toFixed(1);
          return (
            <td key={hour} aria-label={`${hour}시 ${cell ? `${level[cell.level]} ${score}` : "자료 없음"}`}>
              <span className={styles.hour} aria-hidden="true">{hour}시</span>
              {cell ? (
                <span className={`${styles.score} ${cell.level}`}>
                  <span>{level[cell.level]}</span>
                  <b>{score}</b>
                </span>
              ) : "—"}
            </td>
          );
        }) : (
          <td colSpan={hours.length} className={styles.state}>
            {data ? "자료 없음" : isError ? (
              <span role="alert">
                불러오지 못했어요 · <button type="button" aria-label={`${name} 다시 시도`} onClick={() => refetch()}>다시 시도</button>
              </span>
            ) : <div className={styles.loading} role="status" aria-label="불러오는 중" />}
          </td>
        )}
      </tr>
      {source && (data?.pop_note || pattern) && (
        <tr>
          <td colSpan={hours.length + 1} className={styles.note}>
            {data?.pop_note}
            {pattern && <PatternSource />}
          </td>
        </tr>
      )}
      {data?.reason && <tr><Reason text={data.reason} /></tr>}
    </tbody>
  );
}

function SignalTable({ rows, title }: { rows: Row[]; title: string }) {
  return (
    <table className={styles.board} aria-label={title}>
      <thead>
        <tr>
          <th scope="col">상권</th>
          {hours.map((hour) => <th scope="col" key={hour}>{hour}시</th>)}
        </tr>
      </thead>
      {rows.map((row) => <Area key={row.id} {...row} />)}
    </table>
  );
}

export default function Board() {
  const results = useQueries({ queries });
  const rows = results.map((query, i) => ({ id: ids[i], query }));
  const base = rows.filter(({ id }) => !isYajang(id));
  // 스위치가 꺼져 있을 때는 로딩 중에도 야장 묶음을 그리지 않는다.
  const yajang = rows.filter(({ id, query }) => isYajang(id) &&
    !(query.error instanceof Problem && [404, 422].includes(query.error.status)));
  const enabled = yajang.some(({ id, query }) => query.data?.area_id === id);
  const title = "서울 달빛야장 6곳 (2026년 9월 선정)";
  return (
    <>
      <div>
        <h1>오늘 밤 신호</h1>
        <p className="guide">
          {enabled ? "인구와 날씨로, 상권마다" : "서울시 실시간 인구 예측과 날씨로, 상권마다"}{" "}
          <span className="unit">저녁 6시부터 새벽 2시까지</span>{" "}
          <span className="unit">밤 불편 위험을 미리 계산합니다.</span>
        </p>
        <small>
          상권 칸은 그 시각 <span className="unit">점수가 가장 높은 구역의 값입니다.</span>
        </small>
      </div>
      <div>
        {!enabled && base.every(({ query }) => query.isPending) ? (
          <div aria-hidden="true" className={`${styles.times} ${styles.placeholder}`} />
        ) : (
          <Times signals={results.flatMap((row) => row.isSuccess ? [row.data] : [])} />
        )}
        {enabled && (
          <>
            <h2 className={styles.heading}>{title}</h2>
            <nav className={styles.jump} aria-label="달빛야장 신호 바로가기">
              {yajang.map(({ id }) => <a key={id} href={`#${id}`}>{areas[id]}</a>)}
            </nav>
            <SignalTable rows={yajang} title={title} />
            <h2 className={styles.heading}>기준 상권 5곳</h2>
          </>
        )}
        <SignalTable rows={base} title={enabled ? "기준 상권 5곳" : "오늘 밤 신호"} />
      </div>
    </>
  );
}
