"use client";
import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { type S, axes, keys, forecast, noise, fresh } from "@/lib/labels";
import { clock, day, interval, dateTime } from "@/lib/time";
import { Staff, AreaSelect } from "@/components/staff";
import {
  Button,
  Banner,
  Hatch,
  Tabs,
  Card,
  SignalLight,
  Field,
  Wait,
  Table,
  EmptyState,
} from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["merchant", "duty", "ops", "gu"]}>
      {(me) => <Signal me={me} />}
    </Staff>
  );
}
type Assumptions = {
  wi_congest: S["CongestLevel"];
  wi_temp_c: number;
  wi_precip: boolean;
};
function Signal({ me }: { me: S["Me"] }) {
  const [area, select] = useState(me.area_ids[0]);
  const [date, set] = useState(day(me.server_time));
  const [choice, change] = useState<S["SignalRun"] | "compare">();
  const [wi, assume] = useState<Assumptions>();
  const today = date === day(me.server_time);
  const compare = choice === "compare";
  const board = (run: S["SignalRun"]) =>
    ({
      queryKey: ["board", area, date, run, wi],
      queryFn: () =>
        result(
          api.GET("/api/v1/signals", {
            params: { query: { area, date, run, ...wi } },
          }),
        ),
      refetchInterval: interval(me.poll.signal_ms),
    }) as const;
  const daily = useQuery({
    ...board("daily_15"),
    enabled: !!area && !compare && choice !== "live",
  });
  // An empty forecast can change the default, never an explicit tab selection.
  const run =
    choice ??
    (today && !wi && daily.data?.cells.length === 0 ? "live" : "daily_15");
  const live = useQuery({
    ...board("live"),
    enabled: !!area && run === "live",
  });
  const q = run === "live" ? live : daily;
  const c = useQuery({
    queryKey: ["compare", area, date],
    queryFn: () =>
      result(
        api.GET("/api/v1/signals/compare", {
          params: { query: { area, date } },
        }),
      ),
    enabled: !!area && compare && me.features.compare,
  });
  const d = c.data;
  function whatIf(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    change(run);
    assume({
      wi_congest: f.get("congest") as S["CongestLevel"],
      wi_temp_c: Number(f.get("temp")),
      wi_precip: f.has("rain"),
    });
  }
  return (
    <main className="wrap stack">
      <div className="row between">
        <h1>오늘 밤 신호</h1>
        <div className="row">
          <AreaSelect me={me} value={area} change={select} />
          <input
            aria-label="날짜"
            type="date"
            value={date}
            onChange={(e) => {
              if (e.target.value) set(e.target.value);
            }}
          />
        </div>
      </div>
      <Tabs
        items={{
          daily_15: "15시 예보",
          live: "지금",
          ...(me.features.compare ? { compare: "예보 대 실제" } : {}),
        }}
        value={run}
        onSelect={(v) => {
          change(v as typeof run);
          assume(undefined);
        }}
      />
      {!area ? (
        <EmptyState>배정된 상권이 없습니다</EmptyState>
      ) : compare ? (
        d ? (
          <Card>
            <h2>
              {d.total}칸 중 {d.matched}칸 맞음
            </h2>
            <Table
              head={["시각", "15시 예보 혼잡", "실제 혼잡", "결과"]}
              numeric={[0]}
              rows={d.rows.map((x) => [
                x.hour + "시",
                x.forecast_congest ?? "자료 없음",
                x.actual_congest ?? "자료 없음",
                x.match == null ? "자료 없음" : x.match ? "맞음" : "틀림",
              ])}
            />
          </Card>
        ) : (
          <Wait q={c} />
        )
      ) : (
        <>
          {me.features.what_if && (
            <details>
              <summary>가정 바꿔 보기</summary>
              <form className="row assumptions" onSubmit={whatIf}>
                <label className="field">
                  혼잡{" "}
                  <select name="congest" defaultValue="붐빔">
                    {["여유", "보통", "약간 붐빔", "붐빔"].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <Field
                  label="기온(℃)"
                  name="temp"
                  type="number"
                  required
                  min={-30}
                  max={45}
                  step="0.1"
                  defaultValue={20}
                />
                <label>
                  <input type="checkbox" name="rain" /> 강수
                </label>
                <Button type="submit" className="primary">
                  적용
                </Button>
              </form>
            </details>
          )}
          {wi && <Button onClick={() => assume(undefined)}>가정 끄기</Button>}
          {q.error && <Wait q={q} />}
          {q.data ? <Board board={q.data} /> : !q.error && <Wait q={q} />}
          {run === "daily_15" && !wi && today && q.data?.cells.length === 0 && (
            <div className="row between">
              <p>
                {clock(me.server_time) < "15:00"
                  ? "오늘 15시 예보는 15:00에 만들어집니다."
                  : "오늘 15시 예보는 15:00 기준이며 아직 자료가 없습니다."}{" "}
                현재 신호는 ‘지금’ 탭에서 확인하세요.
              </p>
              <Button onClick={() => change("live")}>실시간 신호 보기</Button>
            </div>
          )}
        </>
      )}
    </main>
  );
}
function Board({ board: b }: { board: S["SignalBoard"] }) {
  const [selected, pick] = useState("");
  const cell =
    b.cells.find((c) => c.zone_id + ":" + c.hour === selected) ?? b.cells[0];
  return (
    <Hatch active={b.assumed}>
      <div className="row between">
        <p>
          수집 {clock(b.fetched_at)} · 서울시 자료 {clock(b.data_time)} 기준
        </p>
        <small>계산 {dateTime(b.computed_at)}</small>
      </div>
      {b.freshness !== "fresh" && (
        <Banner tone="yellow">
          {b.freshness === "stale"
            ? clock(b.fetched_at) + " 수집분(최신 아님)"
            : fresh[b.freshness]}
        </Banner>
      )}
      {!cell ? (
        <EmptyState>신호 자료가 없습니다</EmptyState>
      ) : (
        <div className="signals">
          <div className="stack">
            <div className="matrix">
              {b.zones.map((z) => (
                <section key={z.id}>
                  <h3>{z.name}</h3>
                  <div className="hours">
                    {b.hours.map((h) => {
                      const x = b.cells.find(
                        (c) => c.zone_id === z.id && c.hour === h,
                      );
                      return x ? (
                        <Button
                          key={h}
                          className={"cell " + x.level}
                          aria-pressed={cell === x}
                          onClick={() => pick(z.id + ":" + h)}
                        >
                          <span>{h}시</span>
                          <SignalLight small value={x.level} score={x.score} />
                        </Button>
                      ) : (
                        <span key={h}>{h}시 자료 없음</span>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
            <details>
              <summary>계산식 보기</summary>
              <p>
                점수 = (
                {keys(axes)
                  .map((k) => b.weights[k] + "·" + axes[k])
                  .join(" + ")}
                ) × 날씨
              </p>
              <p>
                노랑 {b.thresholds.yellow}점부터 · 빨강 {b.thresholds.red}점부터
              </p>
            </details>
          </div>
          <Card className="basis" aria-live="polite">
            <h2>
              {b.zones.find((z) => z.id === cell.zone_id)?.name} · {cell.hour}시
            </h2>
            <SignalLight value={cell.level} score={cell.score} />
            <p>{cell.reason}</p>
            <Table
              head={["항목", "점수", "가중치", "입력값"]}
              numeric={[1, 2, 3]}
              rows={keys(axes).map((k) => {
                const x = cell.components[k];
                return [axes[k], x.score ?? "제외", x.weight, x.input];
              })}
            />
            <p>
              날씨 ×{cell.weather_multiplier.value} ·{" "}
              {cell.weather_multiplier.input}
            </p>
            <p>
              인구 · {forecast[cell.forecast_basis]}{" "}
              {cell.typical_days != null && `(모은 밤 ${cell.typical_days}일)`}
            </p>
            <p>소음 · {noise[cell.noise_basis]}</p>
            <b>
              센서 {cell.sensors_used.length}대 사용 · {cell.sensors_excluded}대
              제외
            </b>
            {cell.sensors_used.map((s) => (
              <small key={s.id}>
                소음 센서({s.id}) · {s.distance_m}m · 평균 {s.avg_db}dB
              </small>
            ))}
          </Card>
        </div>
      )}
    </Hatch>
  );
}
