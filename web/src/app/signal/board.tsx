"use client";
import { Fragment } from "react";
import { useQueries, type UseQueryResult } from "@tanstack/react-query";
import { api, result } from "../../lib/api/client";
import { fresh, keys, level, type S } from "../../lib/labels";
import { areas } from "../../lib/ops-labels";
import { clock } from "../../lib/time";
import styles from "./signal.module.css";

type Signal = S["PublicSignal"];
// 서울시 야간경제 18~06시. 서버 응답의 night_hours가 있으면 그것을 쓰고, 없을 때만 이 값을 쓴다.
const nightHours = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5];
const seoulHour = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Seoul",
  hour: "numeric",
  hourCycle: "h23",
});

// level_now is a snapshot. Use its query receipt time, not the render clock.
function badgeTime(updatedAt: number, hours: number[]) {
  const hour = Number(seoulHour.format(updatedAt));
  return hours.includes(hour) ? "지금" : "저녁 6시";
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

function Reason({ text, span }: { text: string; span: number }) {
  const parts = text.split(" · ");
  return (
    <td colSpan={span + 1} className={styles.reason} aria-label={text}>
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

function Area({ id, query, hours }: { id: S["AreaId"]; query: UseQueryResult<Signal>; hours: number[] }) {
  const { isError, refetch } = query;
  const data = isError ? undefined : query.data;
  const name = data?.area_name ?? (id === "changdong" ? "창동 신경제 중심지" : areas[id]);
  const ready = data && data.hours.length > 0;
  return (
    <tbody data-area={id}>
      <tr>
        <th scope="row">
          <div className={styles.name}>
            {name}
            {ready && (
              <span className={`badge ${data.level_now}`}>
                {badgeTime(query.dataUpdatedAt, hours)} {level[data.level_now]}
              </span>
            )}
            {data && data.freshness !== "fresh" && (ready || data.freshness !== "missing") && (
              <span className="badge warning">
                {data.freshness === "stale" ? "직전 수집분 사용" : fresh[data.freshness]}
              </span>
            )}
          </div>
        </th>
        {ready ? hours.map((hour) => {
          const cell = data.hours.find((entry) => entry.hour === hour);
          const score = cell?.score.toFixed(1);
          return (
            <td key={hour} aria-label={`${hour}시 ${cell ? `${level[cell.level]} ${score}` : "예측 없음"}`}>
              <span className={styles.hour} aria-hidden="true">{hour}시</span>
              {cell ? (
                <span className={`${styles.score} ${cell.level}`}>
                  <span>{level[cell.level]}</span>
                  <b>{score}</b>
                </span>
              ) : (
                <span className={`${styles.score} ${styles.none}`}>
                  <span>예측</span>
                  <b>없음</b>
                </span>
              )}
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
      {data?.reason && <tr><Reason text={data.reason} span={hours.length} /></tr>}
    </tbody>
  );
}

export default function Board() {
  const rows = useQueries({ queries });
  const loaded = rows.flatMap((row) => (row.isSuccess ? [row.data] : []));
  const hours = loaded.find((signal) => signal.night_hours.length > 0)?.night_hours ?? nightHours;
  const noForecast = loaded.some((signal) => signal.hours.length > 0 && hours.some((h) => !signal.hours.some((x) => x.hour === h)));
  return (
    <div>
      {rows.every((row) => row.isPending) ? (
        <div aria-hidden="true" className={`${styles.times} ${styles.placeholder}`} />
      ) : (
        <Times signals={loaded} />
      )}
      <table className={styles.board} aria-label="오늘 밤 신호">
        <thead>
          <tr>
            <th scope="col">상권</th>
            {hours.map((hour) => <th scope="col" key={hour}>{hour}시</th>)}
          </tr>
        </thead>
        {rows.map((query, i) => <Area key={ids[i]} id={ids[i]} query={query} hours={hours} />)}
      </table>
      {noForecast && (
        <p className={styles.note}>
          <span className="unit">회색 칸은 서울시 인구 예측이 아직 없는 시각입니다.</span>{" "}
          <span className="unit">10분마다 새 자료로 다시 계산해 채웁니다.</span>
        </p>
      )}
    </div>
  );
}
