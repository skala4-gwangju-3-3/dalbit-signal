"use client";
import { Fragment, useState, useSyncExternalStore, type MouseEvent } from "react";
import { useQueries, type UseQueryResult } from "@tanstack/react-query";
import { api, Problem, result } from "../../lib/api/client";
import { fresh, keys, level, type S } from "../../lib/labels";
import { areas, isPastHour, isYajang } from "../../lib/ops-labels";
import { clock } from "../../lib/time";
import { PatternSource } from "./pattern-source";
import styles from "./signal.module.css";

type Signal = S["PublicSignal"];
// 오늘 밤 민원 위험도 18~02시 9칸. 서버 응답의 night_hours가 있으면 그것을 쓰고, 없을 때만 이 값을 쓴다.
const nightHours = [18, 19, 20, 21, 22, 23, 0, 1, 2];
const seoulHour = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Seoul",
  hour: "numeric",
  hourCycle: "h23",
});

// level_now is a snapshot. Use its query receipt time, not the render clock.
function badgeTime(updatedAt: number, hours: number[]) {
  const hour = Number(seoulHour.format(updatedAt));
  if (hours.includes(hour)) return "지금";
  return hour < 6 ? "새벽 2시" : "저녁 6시"; // 03~05시: 마지막 칸(02시) 기준
}

const hourNow = () => Number(seoulHour.format(Date.now()));

const ids = keys(areas);
const queries = ids.map((area) => ({
  queryKey: ["publicSignal", area],
  queryFn: () => result(api.GET("/api/v1/public/signal", { params: { query: { area } } })),
}));

function subscribeArea(notify: () => void) {
  window.addEventListener("hashchange", notify);
  return () => window.removeEventListener("hashchange", notify);
}

function Times({ signals }: { signals: Signal[] }) {
  function latest(key: "date" | "data_time" | "fetched_at") {
    return signals.reduce<string | null>((last, signal) => {
      const value = signal[key];
      return value && (!last || Date.parse(value) > Date.parse(last)) ? value : last;
    }, null);
  }
  const date = latest("date");
  if (!date) return <div className={styles.times} aria-hidden="true" />;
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
              <span>{part}</span>{i < parts.length - 1 && <i> ·</i>}
            </span>
          </Fragment>
        ))}
      </span>
    </td>
  );
}

type Row = { id: S["AreaId"]; query: UseQueryResult<Signal> };
type Schedule = { hours: number[]; now: number };

function Area({ id, query, hours, now, hidden }: Row & Schedule & { hidden: boolean }) {
  const { isError, refetch } = query;
  const data = isError ? undefined : query.data;
  const name = isYajang(id)
    ? areas[id]
    : data?.area_name ?? (id === "changdong" ? "창동 신경제 중심지" : areas[id]);
  const ready = data && data.hours.length > 0;
  const pattern = data?.pop_mode === "pattern";
  const source = pattern ? "평소 패턴 · 실시간 아님" : data?.pop_mode === "borrowed"
    ? `${data.pop_source_name ?? "인근 장소"} 자료 사용` : null;
  const showFreshness = data && data.freshness !== "fresh" &&
    (data.freshness !== "missing" || (ready && !pattern));
  return (
    <tbody data-area={id} data-mode={data?.pop_mode} id={id} hidden={hidden}>
      <tr className={styles.schedule}>
        <th scope="row">
          <div className={styles.name}>
            <strong>{name}</strong>
            {ready && (
              <span className={`badge ${data.level_now}`}>
                {pattern ? "평소" : badgeTime(query.dataUpdatedAt, hours)} {level[data.level_now]}
              </span>
            )}
            {showFreshness && (
              <span className={styles.freshness}>
                {data.freshness === "stale" ? "직전 수집분 사용" : fresh[data.freshness]}
              </span>
            )}
            {source && <span className={styles.source}>{source}</span>}
          </div>
        </th>
        {ready ? hours.map((hour) => {
          const cell = data.hours.find((entry) => entry.hour === hour);
          const score = cell?.score.toFixed(1);
          const current = !pattern && hour === now;
          return (
            <td key={hour} aria-label={`${hour}시 ${cell ? `${level[cell.level]} ${score}` : "예측 없음"}`}
              aria-current={current ? "time" : undefined}>
              <span className={styles.hour} aria-hidden="true">{hour}시{current && " 지금"}</span>
              {!pattern && isPastHour(hours, now, hour) && <span className={styles.past} aria-hidden="true">지난 시각<span className={styles.ref}>(참고)</span></span>}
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
            {data ? (pattern ? (
              <span>실시간 신호 대신 이 시간대의 평소 패턴을 보여 드립니다.</span>
            ) : "자료 없음") : isError ? (
              <span role="alert">
                불러오지 못했어요 · <button type="button" aria-label={`${name} 다시 시도`} onClick={() => refetch()}>다시 시도</button>
              </span>
            ) : <div className={styles.loading} role="status" aria-label="불러오는 중" />}
          </td>
        )}
      </tr>
      {data?.reason && (
        <>
          <tr className={styles.basis}><th colSpan={hours.length + 1}>위험도 근거</th></tr>
          <tr className={styles.evidence}><Reason text={data.reason} span={hours.length} /></tr>
        </>
      )}
      {source && (data?.pop_note || pattern) && (
        <tr className={styles.explanation}>
          <td colSpan={hours.length + 1} className={styles.note}>
            {data?.pop_note}
            {pattern && <PatternSource />}
          </td>
        </tr>
      )}
    </tbody>
  );
}

function SignalTable({ rows, title, hours, selected, now }: Schedule & {
  rows: Row[];
  title: string;
  selected?: Row["id"];
}) {
  return (
    <table className={styles.board} aria-label={title}>
      <thead className="sr-only">
        <tr>
          <th scope="col">상권</th>
          {hours.map((hour) => (
            <th scope="col" key={hour}>{hour}시</th>
          ))}
        </tr>
      </thead>
      {rows.map((row) => (
        <Area key={row.id} {...row} hours={hours} now={now} hidden={selected !== undefined && selected !== row.id} />
      ))}
    </table>
  );
}

function Legend() {
  return (
    <ul className={styles.legend} aria-label="색 범례">
      <li><i className={`${styles.dot} ${styles.green}`} aria-hidden="true" />초록 40 미만</li>
      <li><i className={`${styles.dot} ${styles.yellow}`} aria-hidden="true" />노랑 40 이상</li>
      <li><i className={`${styles.dot} ${styles.red}`} aria-hidden="true" />빨강 70 이상</li>
      <li><i className={styles.dot} aria-hidden="true" />자료 없음 · 평소 패턴</li>
    </ul>
  );
}

export default function Board() {
  const hash = useSyncExternalStore(subscribeArea, () => location.hash.slice(1), () => "");
  const [compare, setCompare] = useState(false);
  const results = useQueries({ queries });
  const rows = results.map((query, i) => ({ id: ids[i], query }));
  const loaded = results.flatMap((row) => (row.isSuccess ? [row.data] : []));
  const hours = loaded.find((signal) => signal.night_hours.length > 0)?.night_hours ?? nightHours;
  const noForecast = loaded.some((signal) => signal.hours.length > 0 && hours.some((h) => !signal.hours.some((x) => x.hour === h)));
  const base = rows.filter(({ id }) => !isYajang(id));
  // 스위치가 꺼져 있을 때는 로딩 중에도 야장 묶음을 그리지 않는다.
  const yajang = rows.filter(({ id, query }) => isYajang(id) &&
    !(query.error instanceof Problem && [404, 422].includes(query.error.status)));
  const enabled = yajang.some(({ id, query }) => query.data?.area_id === id);
  const choices = enabled ? yajang : base;
  const selected = choices.find(({ id }) => id === hash) ?? choices[0];
  const resolving = !enabled && yajang.some(({ query }) => query.isPending);
  const title = enabled ? "서울 달빛야장 1기 6곳 (2026년 9월 선정)" : "실시간 데이터 상권 5곳";
  const now = hourNow();
  const live = loaded.filter((signal) => signal.pop_mode !== "pattern" && signal.hours.length > 0);
  const allGreen = live.length > 0 && live.every((signal) => signal.hours.every((cell) => cell.level === "green"));

  function choose(event: MouseEvent<HTMLAnchorElement>) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    // 주소와 뒤로 가기는 유지하되, 브라우저가 시간표로 스크롤해 선택지를 밀어내지 않게 한다.
    event.preventDefault();
    const next = event.currentTarget.hash;
    if (location.hash !== next) {
      history.pushState(null, "", next);
      window.dispatchEvent(new Event("hashchange"));
    }
    setCompare(false);
  }

  return (
    <>
      <div className={styles.intro}>
        <h1>민원 위험도</h1>
        <Times signals={loaded} />
        <p>저녁 6시부터 새벽 2시까지의 생활 불편 위험입니다.</p>
      </div>
      <section className={styles.panel} aria-busy={resolving || selected.query.isPending}>
        <div className={styles.group}>
          <h2>{enabled ? <>서울 달빛야장 1기 6곳 <small>2026년 9월 선정</small></> : title}</h2>
          <button type="button" aria-pressed={compare} onClick={() => setCompare(!compare)}>전체 비교</button>
        </div>
        <nav className={styles.jump} aria-label={enabled ? "달빛야장 민원 위험도 바로가기" : "상권 민원 위험도 바로가기"}>
          {choices.map(({ id, query }) => {
            const data = query.isError ? undefined : query.data;
            const tone = data?.hours.length && data.pop_mode !== "pattern" ? data.level_now : undefined;
            return (
              <a
                key={id}
                data-level={tone}
                aria-current={!compare && selected.id === id ? "location" : undefined}
                title={tone ? `${areas[id]} ${badgeTime(query.dataUpdatedAt, hours)} ${level[tone]}` : undefined}
                onClick={choose}
                href={`#${id}`}>{areas[id]}</a>
            );
          })}
        </nav>
        <div className={styles.key}>
          <Legend />
          <p role="status">
            {allGreen
              ? "오늘 밤은 모두 초록 — 노랑·빨강이면 상생지원단에 할 일이 갑니다"
              : "15시 예보가 노랑·빨강이면 상생지원단에 할 일이 갑니다."}
          </p>
        </div>
        <SignalTable rows={choices} title={title} hours={hours} selected={compare ? undefined : selected.id} now={now} />
        <div className={styles.notes}>
          <p>상권 안에 구역이 여럿이면 가장 높은 값을 보여 줍니다.</p>
          <p>소음은 실시간 측정값이 아닌 11~12월 초 같은 시간대 평균입니다.</p>
        </div>
        {now < 6 && !hours.includes(now) && <p className={styles.note} role="status">오늘 밤 민원 위험도는 새벽 2시까지예요</p>}
        {noForecast && (
          <p className={styles.note}>
            <span className="unit">회색 칸은 서울시 인구 예측이 아직 없는 시각입니다.</span>{" "}
            <span className="unit">10분마다 새 자료로 다시 계산해 채웁니다.</span>
          </p>
        )}
      </section>
      {resolving && <div className={styles.pending} aria-hidden="true" />}
      {enabled && (
        <details className={styles.raw}>
          <summary>실시간 데이터 상권 5곳</summary>
          <p className={styles.note}>
            서울시가 실시간 인구를 공개하는 121곳에는 달빛야장 1기 상권이 없어 인근 상권의 자료를 씁니다.{" "}
            가까운 관측 장소가 없는 상봉은 평소 패턴만 보여 줍니다. 성수카페거리는 본선 시연 때 쓴 상권이었어요.
          </p>
          <SignalTable rows={base} title="실시간 데이터 상권 5곳" hours={hours} now={now} />
        </details>
      )}
    </>
  );
}
