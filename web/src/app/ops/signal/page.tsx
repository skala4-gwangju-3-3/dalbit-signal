"use client";
import { useView, updateView } from "@/lib/view";
import {
  useState,
  useSyncExternalStore,
  type FormEvent,
  type ReactNode,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import {
  type S,
  level,
  axes,
  keys,
  forecast,
  noise,
  fresh,
} from "@/lib/labels";
import { clock, day, interval, dateTime, signalHour } from "@/lib/time";
import { formatNumber, formatUnits } from "@/lib/number";
import { Select } from "@/components/ui/select";
import { Staff, AreaSelect } from "@/components/staff";
import {
  Button,
  Dialog,
  Badge,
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
  const { area, query } = useView(me);
  const param = query.get("date") ?? "";
  const date =
    /^\d{4}-\d{2}-\d{2}$/.test(param) &&
    Number.isFinite(Date.parse(param)) &&
    day(param) === param
      ? param
      : day(me.server_time);
  const tab = query.get("run");
  const choice =
    tab === "daily_15" ||
    tab === "live" ||
    (tab === "compare" && me.features.compare)
      ? tab
      : undefined;
  function change(run: S["SignalRun"] | "compare") {
    updateView({ run, cell: undefined });
  }
  const [wi, assume] = useState<Assumptions>();
  const [modal, show] = useState("");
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
    show("");
    change(run);
    assume({
      wi_congest: f.get("congest") as S["CongestLevel"],
      wi_temp_c: Number(f.get("temp")),
      wi_precip: f.has("rain"),
    });
  }
  return (
    <main className="ops signal-page">
      <div className="row between toolbar">
        <h1>오늘 밤 신호</h1>{" "}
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
        <div className="row filters">
          <AreaSelect
            me={me}
            value={area}
            change={(area) => updateView({ area, cell: undefined })}
          />
          <label className="local-date">
            <span aria-hidden="true">
              {date.replaceAll("-", ". ")}. (
              {"일월화수목금토"[new Date(date + "T00:00:00Z").getUTCDay()]})
            </span>
            <svg
              width="16"
              height="16"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              aria-hidden="true"
            >
              <rect x="2" y="4" width="16" height="14" rx="2" />
              <path d="M6 2v4m8-4v4M2 9h16" />
            </svg>
            <input
              aria-label="날짜"
              type="date"
              onClick={(e) => {
                if (e.currentTarget.showPicker) e.currentTarget.showPicker();
              }}
              value={date}
              onChange={(e) => {
                if (e.target.value)
                  updateView({ date: e.target.value, cell: undefined });
              }}
            />
          </label>
        </div>
      </div>
      {!area ? (
        <EmptyState>배정된 상권이 없습니다</EmptyState>
      ) : run === "compare" ? (
        d ? (
          <Card className="compare">
            <h2>
              {formatNumber(d.total)}칸 중 {formatNumber(d.matched)}칸 맞음
            </h2>
            <Table
              head={["시각", "15시 예보 혼잡", "실제 혼잡", "결과"]}
              rows={d.rows.map((x) => [
                x.hour + "시",
                x.forecast_congest ?? "자료 없음",
                x.actual_congest ?? "자료 없음",
                <Badge
                  key="result"
                  tone={x.match == null ? "" : x.match ? "green" : "red"}
                >
                  {x.match == null ? "—" : x.match ? "맞음" : "틀림"}
                </Badge>,
              ])}
            />
          </Card>
        ) : (
          <Wait q={c} />
        )
      ) : (
        <>
          <div className="row between signal-info">
            {q.data && (
              <small className="row">
                {q.data.assumed && <Badge tone="yellow">가정값</Badge>}
                <span>
                  수집 {clock(q.data.fetched_at)} · 서울시 자료{" "}
                  {clock(q.data.data_time)} 기준
                </span>
                <span>계산 {dateTime(q.data.computed_at)}</span>
                {q.data.freshness !== "fresh" && (
                  <Badge tone="yellow">{fresh[q.data.freshness]}</Badge>
                )}
              </small>
            )}
            {wi && <Button onClick={() => assume(undefined)}>가정 끄기</Button>}
          </div>
          {modal && (
            <Dialog title={modal} close={() => show("")}>
              {modal === "가정 바꿔 보기" ? (
                <form className="stack assumptions" onSubmit={whatIf}>
                  <div className="field">
                    혼잡
                    <Select
                      label="혼잡"
                      name="congest"
                      defaultValue={wi?.wi_congest ?? "붐빔"}
                      options={["여유", "보통", "약간 붐빔", "붐빔"]}
                    />
                  </div>
                  <Field
                    label="기온(℃)"
                    name="temp"
                    type="number"
                    required
                    min={-30}
                    max={45}
                    step="0.1"
                    defaultValue={wi?.wi_temp_c ?? 20}
                  />
                  <label>
                    <input
                      type="checkbox"
                      name="rain"
                      defaultChecked={wi?.wi_precip}
                    />{" "}
                    강수
                  </label>
                  <Button type="submit" className="primary">
                    적용
                  </Button>
                </form>
              ) : (
                q.data && (
                  <>
                    <p>
                      점수 = (
                      {keys(axes)
                        .map((k) => q.data.weights[k] + "·" + axes[k])
                        .join(" + ")}
                      ) × 날씨
                    </p>
                    <p>
                      노랑 {q.data.thresholds.yellow.toFixed(1)}점부터 · 빨강{" "}
                      {q.data.thresholds.red.toFixed(1)}점부터
                    </p>
                  </>
                )
              )}
            </Dialog>
          )}
          {q.error && <Wait q={q} />}
          {q.data ? (
            <Board board={q.data} selected={query.get("cell")} run={run}>
              <div className="row basis-tools">
                {me.features.what_if && (
                  <Button onClick={() => show("가정 바꿔 보기")}>
                    가정 바꿔 보기
                  </Button>
                )}
                <Button onClick={() => show("계산식 보기")}>계산식 보기</Button>
              </div>
            </Board>
          ) : (
            !q.error && <Wait q={q} />
          )}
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
// On a phone four zone columns fit without truncating any of the nine hours.
const compact = () =>
  matchMedia("(max-width: 719px), (1024px <= width < 1200px)");
function watchWidth(notify: () => void) {
  const media = compact();
  media.addEventListener("change", notify);
  return () => media.removeEventListener("change", notify);
}

function Board({
  board: b,
  selected,
  run,
  children,
}: {
  board: S["SignalBoard"];
  selected: string | null;
  run: S["SignalRun"];
  children: ReactNode;
}) {
  const vertical = useSyncExternalStore(
    watchWidth,
    () => compact().matches,
    () => false,
  );
  const zones = b.zones.map((z) => z.name.match(/\d+구역$/)?.[0] ?? z.name);
  const hours = b.hours.map((h) => `${h}시`);
  const columns = vertical ? zones : hours;
  const rows = vertical ? hours : zones;
  function pick(cell: string) {
    updateView({ cell, run });
  }
  const cell =
    b.cells.find((c) => c.zone_id + ":" + c.hour === selected) ??
    b.cells.find(
      (c) => c.zone_id === b.zones[0]?.id && c.hour === b.hours[0],
    ) ??
    b.cells[0];
  if (!cell)
    return (
      <Card>
        <div className="row between">
          <EmptyState>신호 자료가 없습니다</EmptyState>
          {children}
        </div>
      </Card>
    );
  const peak = b.cells.reduce((best, x) => (x.score > best.score ? x : best));
  const tied = b.cells.filter((x) => x.score === peak.score).length - 1;
  const peakZone = zones[b.zones.findIndex((z) => z.id === peak.zone_id)];
  const redCount = b.cells.filter((x) => x.level === "red").length;
  const zoneIndex = b.zones.findIndex((z) => z.id === cell.zone_id);
  const zone = zones[zoneIndex];
  const areaPrefix = b.zones[zoneIndex]?.name.slice(0, -zone.length);
  const explanation = cell.reason.replace(
    /^(?:가정값 · )?(?:[일월화수목금토] )?\d+시 (?:초록|노랑|빨강)\(\d+(?:\.\d+)?점\)(?: · |$)/,
    "",
  );
  return (
    <div className={b.assumed ? "signals hatch" : "signals"}>
      <Card className="matrix">
        <div className="row between">
          <h2>구역별 신호</h2>
          <div className="row legend">
            {(["green", "yellow", "red"] as const).map((v) => (
              <SignalLight small key={v} value={v} />
            ))}
          </div>
        </div>
        <div className="table-scroll">
          <table aria-label="시간대별 신호 점수">
            <thead>
              <tr>
                <th scope="col">{vertical ? "시간" : "구역"}</th>
                {columns.map((name) => (
                  <th scope="col" key={name}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((name, i) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  {columns.map((key, j) => {
                    const z = b.zones[vertical ? j : i];
                    const h = b.hours[vertical ? i : j];
                    const x = b.cells.find(
                      (c) => c.zone_id === z.id && c.hour === h,
                    );
                    return (
                      <td key={key}>
                        {x ? (
                          <Button
                            className={"cell " + x.level}
                            aria-label={`${z.name} ${h}시 ${level[x.level]} ${x.score.toFixed(1)}점`}
                            aria-pressed={cell === x}
                            onClick={() => pick(z.id + ":" + h)}
                          >
                            <i aria-hidden="true" />
                            <strong>{x.score.toFixed(1)}점</strong>
                          </Button>
                        ) : (
                          "—"
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <small>점수를 선택하면 계산 근거를 볼 수 있습니다.</small>
        <div className="row between matrix-total">
          <span>
            최고 점수 <b>{peak.score.toFixed(1)}점</b>
          </span>
          <span>
            {peakZone} {peak.hour}시{tied > 0 && ` 외 ${formatNumber(tied)}칸`}
          </span>
          <span>
            빨강 <b>{formatNumber(redCount)}칸</b>
          </span>
        </div>
      </Card>
      <Card className="basis" aria-live="polite">
        <div className="row between">
          <h2>
            <span className="basis-area">{areaPrefix}</span>
            {zone} · {cell.hour}시
          </h2>
          {children}
        </div>
        <div className="basis-summary">
          <p>
            {signalHour(b.date, cell.hour)} ·{" "}
            <strong className={cell.level}>
              {level[cell.level]} {cell.score.toFixed(1)}점
            </strong>
          </p>
          {explanation && <p>{formatUnits(explanation)}</p>}
        </div>
        <Table
          head={["항목", "점수", "가중치", "입력값"]}
          numeric={[1, 2, 3]}
          rows={keys(axes).map((k) => {
            const x = cell.components[k];
            return [
              axes[k],
              x.score?.toFixed(1) ?? "제외",
              x.weight,
              formatUnits(x.input.replace("주거 비율 ", "비율 ")),
            ];
          })}
          total={[
            "합계",
            cell.score.toFixed(1),
            "—",
            `날씨 ×${cell.weather_multiplier.value} 반영`,
          ]}
        />
        <div className="basis-notes">
          <p>날씨 · {cell.weather_multiplier.input}</p>
          <p>
            인구 · {forecast[cell.forecast_basis]}{" "}
            {cell.typical_days != null &&
              `(모은 밤 ${formatNumber(cell.typical_days)}일)`}
          </p>
          <p>소음 · {noise[cell.noise_basis]}</p>
          <p>
            센서 {formatNumber(cell.sensors_used.length)}대 사용 ·{" "}
            {formatNumber(cell.sensors_excluded)}대 제외
          </p>
          {cell.sensors_used.map((s) => (
            <small key={s.id}>
              소음 센서({s.id}) · {formatNumber(s.distance_m)}m · 평균{" "}
              {s.avg_db}dB
            </small>
          ))}
        </div>
      </Card>
    </div>
  );
}
