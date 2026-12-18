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
import { type S, level, keys, fresh } from "@/lib/labels";
import { axes, forecast, isPastHour, noise, shortZone, zoneNo } from "@/lib/ops-labels";
import { MetaList } from "@/components/meta-list";
import {
  clock,
  day,
  interval,
  dateTime,
  formatTime,
  signalHour,
} from "@/lib/time";
import { nightDates, comparison, subtotal } from "@/lib/signal";
import { formatNumber, formatUnits } from "@/lib/number";
import { Select } from "@/components/ui/select";
import { WarmNight, warmNight } from "./warm-night";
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
  const dates = nightDates(me.server_time);
  const explicit =
    /^\d{4}-\d{2}-\d{2}$/.test(param) &&
    Number.isFinite(Date.parse(param)) &&
    day(param) === param
      ? param
      : undefined;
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
  const compare = choice === "compare";
  const candidate = explicit ?? dates.compare;
  const compareQuery = (date: string) =>
    ({
      queryKey: ["compare", area, date],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        result(
          api.GET("/api/v1/signals/compare", {
            params: { query: { area, date } },
            signal,
          }),
        ),
      refetchInterval: interval(me.poll.signal_ms),
    }) as const;
  const recent = useQuery({
    ...compareQuery(candidate),
    enabled: !!area && compare,
  });
  const fallback =
    compare &&
    !explicit &&
    candidate !== dates.yesterday &&
    !!recent.data &&
    !recent.data.rows.some((x) => x.forecast_congest && x.actual_congest);
  const previous = useQuery({
    ...compareQuery(dates.yesterday),
    enabled: !!area && fallback,
  });
  const c = fallback ? previous : recent;
  const date = compare
    ? fallback
      ? dates.yesterday
      : candidate
    : (explicit ?? dates.night);
  const today = date === dates.night;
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
  // The first tab is the current signal; the 15:00 forecast is opt-in.
  const run = choice ?? "live";
  const daily = useQuery({
    ...board("daily_15"),
    enabled: !!area && run === "daily_15",
  });
  const live = useQuery({
    ...board("live"),
    enabled: !!area && run === "live",
  });
  const q = run === "live" ? live : daily;
  const d = c.data && comparison(c.data.rows);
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
        <h1>민원 위험도</h1>{" "}
        <Tabs
          items={{
            live: "지금",
            daily_15: "15시 예보",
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
              {formatTime(date, "date", me.server_time)}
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
          <Comparison
            data={d}
            yesterday={date === dates.yesterday}
            live={today}
            retry={() => {
              updateView({ date: dates.yesterday, cell: undefined });
              if (date === dates.yesterday) void c.refetch();
            }}
          />
        ) : (
          <Wait q={c} />
        )
      ) : (
        <>
          <div className="row between signal-info">
            {q.data && (
              <div className="row">
                {q.data.assumed && <Badge>가정값</Badge>}
                <MetaList
                  items={[
                    ["수집", clock(q.data.fetched_at)],
                    ["서울시 자료 기준", clock(q.data.data_time)],
                    ["계산", dateTime(q.data.computed_at)],
                  ]}
                />
                {q.data.freshness === "stale" ? (
                  <Badge tone="warning">직전 수집분 사용</Badge>
                ) : (
                  q.data.freshness !== "fresh" && (
                    <Badge>{fresh[q.data.freshness]}</Badge>
                  )
                )}
              </div>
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
                    비 옴
                  </label>
                  <Button type="submit" className="primary">
                    적용
                  </Button>
                </form>
              ) : (
                q.data && (
                  <>
                    <p className="formula">
                      점수 = (
                      {keys(axes)
                        .map((k) => `${q.data.weights[k]}×${axes[k]}`)
                        .join(" + ")}
                      ) × 날씨 보정
                    </p>
                    <Legend thresholds={q.data.thresholds} formula />
                  </>
                )
              )}
            </Dialog>
          )}
          {run === "daily_15" && (
            <p className="tab-note">
              오후 3시에 고정한 예보입니다. 그 뒤 바뀐 값은 ‘지금’ 탭에서 봅니다.
            </p>
          )}
          {q.error && <Wait q={q} />}
          {q.data ? (
            <Board
              board={q.data}
              selected={query.get("cell")}
              run={run}
              hour={today ? Number(clock(me.server_time).slice(0, 2)) : undefined}
            >
              <div className="row basis-tools">
                {me.features.what_if && (
                  <Button onClick={() => show("가정 바꿔 보기")}>
                    가정 바꿔 보기
                  </Button>
                )}
                <Button onClick={() => show("계산식 보기")}>계산식 보기</Button>
                {me.features.what_if && <WarmNight on={wi?.wi_congest === "붐빔" && wi.wi_temp_c === 20 && !wi.wi_precip} apply={() => { change(run); assume({ ...warmNight }); }} />}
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
  hour: now,
  children,
}: {
  board: S["SignalBoard"];
  selected: string | null;
  run: S["SignalRun"];
  hour?: number;
  children: ReactNode;
}) {
  const vertical = useSyncExternalStore(
    watchWidth,
    () => compact().matches,
    () => false,
  );
  const zones = b.zones.map((z) => zoneNo(z.name));
  const hours = b.hours.map((h) => `${h}시`);
  const columns = vertical ? zones : hours;
  const rows = vertical ? hours : zones;
  function pick(cell: string) {
    updateView({ cell, run });
  }
  const cell =
    b.cells.find((c) => c.zone_id + ":" + c.hour === selected) ??
    // Default to the current hour (18~02); outside the night window, the first hour.
    b.cells.find(
      (c) =>
        c.zone_id === b.zones[0]?.id &&
        c.hour === (now != null && b.hours.includes(now) ? now : b.hours[0]),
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
  // A cell with no population forecast is shown grey and kept out of the summary so it never reads as a green night.
  const scored = b.cells.filter((x) => x.forecast_basis !== "none");
  const peak = scored.reduce((best, x) => (x.score > best.score ? x : best), scored[0] ?? cell);
  const tied = scored.filter((x) => x.score === peak.score).length - 1;
  const peakZone = zones[b.zones.findIndex((z) => z.id === peak.zone_id)];
  const redCount = scored.filter((x) => x.level === "red").length;
  const zoneIndex = b.zones.findIndex((z) => z.id === cell.zone_id);
  const zone = zones[zoneIndex];
  const zoneFull = b.zones[zoneIndex]?.name ?? "";
  const areaPrefix = zoneFull.endsWith(zone)
    ? zoneFull.slice(0, -zone.length)
    : shortZone(zoneFull) + " ";
  const yellowCount = scored.filter((x) => x.level === "yellow").length;
  return (
    <div className={b.assumed ? "signals hatch" : "signals"}>
      <Card className={zones.length === 1 && !vertical ? "matrix one-row" : "matrix"}>
        <div className="row between matrix-heading">
          <div>
            <h2>구역별 신호</h2>
            <small>
              칸을 누르면 <span className="side-hint">오른쪽에</span>
              <span className="below-hint">아래에</span> 계산 근거가 나옵니다
            </small>
          </div>
          <Legend thresholds={b.thresholds} />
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
                            className={"cell " + (x.forecast_basis === "none" ? "none" : x.level)}
                            aria-label={
                              x.forecast_basis === "none"
                                ? `${shortZone(z.name)} ${h}시 예측 없음`
                                : `${shortZone(z.name)} ${h}시 ${level[x.level]} ${x.score.toFixed(1)}점`
                            }
                            aria-pressed={cell === x}
                            onClick={() => pick(z.id + ":" + h)}
                          >
                            <i aria-hidden="true" />
                            <strong>{x.forecast_basis === "none" ? "예측 없음" : `${x.score.toFixed(1)}점`}</strong>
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
        <MetaList
          summary
          items={[
            [
              "가장 높은 칸",
              `${peak.score.toFixed(1)}점`,
              `${peakZone} ${peak.hour}시${tied > 0 ? ` 외 ${formatNumber(tied)}칸` : ""}`,
            ],
            ["노랑", `${formatNumber(yellowCount)}칸`],
            ["빨강", `${formatNumber(redCount)}칸`],
          ]}
        />
      </Card>
      <Card className="basis" aria-live="polite">
        <div className="row between">
          <h2 title={signalHour(b.date, cell.hour)}>
            <span className="basis-area">{areaPrefix}</span>
            {zone} · {cell.hour}시
            {isPastHour(b.hours, now, cell.hour) && <small className="unit"> · 지난 시각(참고)</small>}
          </h2>
          {children}
        </div>
        <p>
          {cell.forecast_basis === "none" ? (
            <>
              <span className="unit">인구 예측이 아직 없어 신호를 내지 않습니다.</span>{" "}
              <span className="unit">아래 점수는 주거·소음만의 참고값입니다.</span>
            </>
          ) : (
            <SignalLight small value={cell.level} score={cell.score} />
          )}
        </p>
        <Invoice cell={cell} />
        <Scale score={cell.score} thresholds={b.thresholds} />
      </Card>
    </div>
  );
}
type Thresholds = S["SignalBoard"]["thresholds"];
function Legend({
  thresholds: { yellow, red },
  formula = false,
}: {
  thresholds: Thresholds;
  formula?: boolean;
}) {
  return (
    <div className="legend" aria-label="신호 기준">
      <SignalLight
        small
        value="green"
        range={`0~${yellow - 1}${formula ? "점" : ""}`}
      />
      <SignalLight
        small
        value="yellow"
        range={formula ? `${yellow}점부터` : `${yellow}~${red - 1}`}
      />
      <SignalLight
        small
        value="red"
        range={formula ? `${red}점부터` : `${red} 이상`}
      />
    </div>
  );
}
function Scale({
  score,
  thresholds: { yellow, red },
}: {
  score: number;
  thresholds: Thresholds;
}) {
  return (
    <div
      className="score-scale"
      role="img"
      aria-label={`신호 기준 0~100점 중 ${score.toFixed(1)}점, 노랑 ${yellow}점부터, 빨강 ${red}점부터`}
    >
      <div
        className="track"
        style={{
          background: `linear-gradient(to right,var(--green) ${yellow}%,var(--yellow) ${yellow}% ${red}%,var(--red) ${red}%)`,
        }}
      >
        <i style={{ left: `${score}%` }} />
        {[0, yellow, red, 100].map((n) => (
          <span key={n} style={{ left: `${n}%` }}>
            {n}
          </span>
        ))}
      </div>
    </div>
  );
}
function Invoice({ cell }: { cell: S["SignalCell"] }) {
  const {
    components,
    weather_multiplier: weather,
    sensors_used: sensors,
  } = cell;
  const [conditions, source] = weather.input.split(" · ");
  const pop = components.population.input;
  const inputs = {
    population: pop.match(/^['‘"]([^'’"]+)['’"]/)?.[1] ?? pop,
    residential: components.residential.input.replace(
      /(?: · )?(?:주거 )?비율 ([\d.]+)/,
      (_, n) => ` (주거 비율 ${Number(n).toFixed(2)})`,
    ),
    noise: components.noise.input,
  };
  const sources = {
    population: pop.includes("가정값")
      ? "가정값"
      : forecast[cell.forecast_basis] +
        (cell.typical_days != null
          ? ` (모은 밤 ${formatNumber(cell.typical_days)}일)`
          : ""),
    residential: "고정 자료",
    noise:
      noise[cell.noise_basis] +
      (cell.sensors_excluded
        ? `, 멈춘 센서 ${formatNumber(cell.sensors_excluded)}대 제외`
        : ""),
  };
  const sum = subtotal(cell);
  const missing = keys(axes).some((k) => components[k].score == null);
  return (
    <>
      <Table
        head={[
          { label: "항목", width: "76px" },
          { label: "입력값", align: "start" },
          ...["점수", "가중치", "반영"].map((label) => ({
            label,
            align: "end" as const,
            width: "64px",
          })),
        ]}
        rows={[
          ...keys(axes).map((k) => {
            const { score, weight } = components[k];
            return [
              axes[k],
              <div key="input">
                {score == null ? "자료 없음" : formatUnits(inputs[k])}
                {(score != null ||
                  (k === "noise" && cell.sensors_excluded > 0)) && (
                  <small
                    className={k === "noise" ? "sensor-note" : undefined}
                    title={
                      k === "noise"
                        ? sensors
                            .map(
                              (s) =>
                                `${s.id} · ${s.distance_m === 0 ? "구역 안" : formatNumber(s.distance_m) + "m"} · 평균 ${s.avg_db}dB`,
                            )
                            .concat(
                              cell.sensors_excluded
                                ? ["자료 출처 기준: 값이 멈춘 센서 제외"]
                                : [],
                            )
                            .join(", ")
                        : undefined
                    }
                  >
                    {sources[k]}
                  </small>
                )}
              </div>,
              score?.toFixed(1) ?? "—",
              score == null ? (
                <span key="excluded" className="excluded">
                  제외
                </span>
              ) : (
                `×${weight}`
              ),
              score == null ? "—" : (score * weight).toFixed(1),
            ];
          }),
          ...(sum != null
            ? [[<b key="sum">가중합</b>, "", "", "", <b key="n">{sum}</b>]]
            : []),
          [
            "날씨 보정",
            <div key="weather">
              {conditions.replace("(가정값)", "").replace(/\s*\(/, " (")}
              <small>{conditions.includes("가정값") ? "가정값" : source}</small>
            </div>,
            "",
            "",
            `×${weather.value}`,
          ],
        ]}
        total={[
          "최종 점수",
          "",
          "",
          <SignalLight small key="level" value={cell.level} />,
          cell.score.toFixed(1),
        ]}
      />
      {missing && (
        <small>
          빠진 항목은 빼고 남은 가중치를 합이 1이 되게 다시 나눴습니다.
        </small>
      )}
    </>
  );
}
function Stage({
  value,
  empty,
}: {
  value: S["CongestLevel"] | null;
  empty: string;
}) {
  return (
    <span className="stage" data-stage={value}>
      {value ?? empty}
    </span>
  );
}
function Comparison({
  data: d,
  yesterday,
  live,
  retry,
}: {
  data: ReturnType<typeof comparison>;
  yesterday: boolean;
  live: boolean;
  retry: () => void;
}) {
  // 오늘 밤은 아직 안 지난 시각(실제 값 없음) 줄을 한 줄로 접는다.
  const upcoming = live ? d.details.filter((x) => x.actual_congest == null) : [];
  const firstUpcoming = upcoming.length
    ? d.details.findIndex((x) => x.actual_congest == null)
    : -1;
  const trailing =
    firstUpcoming >= 0 &&
    d.details.slice(firstUpcoming).every((x) => x.actual_congest == null);
  const past = trailing ? d.details.slice(0, firstUpcoming) : d.details;
  const folded = trailing ? upcoming : [];
  function bands(sign: number) {
    return [1, 2, 3]
      .flatMap((n) => {
        const count = d.details.filter((x) => x.delta === n * sign).length;
        return count ? [`${n}단계 ${formatNumber(count)}칸`] : [];
      })
      .join(", ");
  }
  return (
    <div className="compare">
      {d.total > 0 ? (
        <>
          <Card>
            <Table
              head={["시각", "인구 예측", "실제 혼잡", "결과", "차이"].map(
                (label) => ({ label, align: "center" as const }),
              )}
              rows={[
                ...past.map((x) => [
                  x.hour + "시",
                  <Stage key="f" value={x.forecast_congest} empty="예측 없음" />,
                  <Stage key="a" value={x.actual_congest} empty="실제 없음" />,
                  x.delta == null ? (
                    "—"
                  ) : (
                    <Badge key="result" tone={x.delta === 0 ? "navy" : ""}>
                      {x.delta === 0 ? "맞음" : "틀림"}
                    </Badge>
                  ),
                  x.delta ? (
                    <span key="difference" className="delta">
                      {Math.abs(x.delta)}단계 {x.delta > 0 ? "높게" : "낮게"} 봄
                    </span>
                  ) : (
                    x.difference
                  ),
                ]),
                ...(folded.length
                  ? [
                      [
                        `${folded[0].hour}~${folded[folded.length - 1].hour}시`,
                        <span key="wait" className="tab-note">
                          아직 안 지남 ({folded.length}칸) — 시각이 지나면 채워집니다
                        </span>,
                        "",
                        "",
                        "",
                      ],
                    ]
                  : []),
              ]}
            />
          </Card>
          <Card>
            <h2>
              서울시 인구 예측 <small>15시에 받은 예측</small>
            </h2>
            <MetaList
              summary
              items={[
                [
                  "맞음",
                  `${formatNumber(d.matched)}칸`,
                  `${formatNumber(d.total)}칸 중`,
                ],
                ["예측이 높음", `${d.high}칸`, bands(1)],
                ["예측이 낮음", `${d.low}칸`, bands(-1)],
              ]}
            />
            <ul>
              <li>맞음은 혼잡 단계가 같을 때만 셉니다.</li>
              <li>
                이 표는 신호 계산에 쓰는 서울시 인구 예측의 정확도입니다. 우리
                신호의 적중도는 시범 운영 뒤 측정합니다.
              </li>
            </ul>
          </Card>
        </>
      ) : (
        <Card>
          <div className="row between">
            <h2>이날은 아직 비교할 자료가 없어요</h2>
            <Button onClick={retry}>
              {yesterday ? "다시 확인" : "어젯밤 보기"}
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}
