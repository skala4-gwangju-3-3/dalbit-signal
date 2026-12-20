"use client";
import { toast } from "@/lib/toast";
import { useView, updateView } from "@/lib/view";
import dynamic from "next/dynamic";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, useRef, useEffect, useSyncExternalStore } from "react";
import MapPanel, { canShowMap } from "./map-loader";
import { Alerts } from "@/components/alerts";
import { AreaDuty } from "@/components/duty";
import Share from "./share";
import { api, csrf, result, getAreas } from "@/lib/api/client";
import { type S, category, keys } from "@/lib/labels";
import { areaGroups, areaSource, areaOptions, shortZone, metricsScope, metricsTitle } from "@/lib/ops-labels";
import { MetaList } from "@/components/meta-list";
import { interval, clock, duration, lastWeek, formatTime } from "@/lib/time";
import { formatNumber, formatUnits } from "@/lib/number";
import { WhyLive } from "@/components/why-live";
import { Staff, ReportCard, FirstReport, useReports } from "@/components/staff";
import { queues, truncation } from "@/lib/reports";
import { Select } from "@/components/ui/select";
import { List } from "@/components/list";
import { Detail } from "@/components/detail";
import {
  Button,
  WriteButton,
  Banner,
  Badge,
  Field,
  Dialog,
  Drawer,
  Tabs,
  Table,
  Wait,
  ErrorState,
  EmptyState,
  Skeleton,
} from "@/components/ui";
const Bars = dynamic(() => import("./bars"));
export default function Dashboard({ nonce }: { nonce: string }) {
  return (
    <Staff allow={["ops", "gu", "duty"]}>
      {(me) => <Overview me={me} nonce={nonce} />}
    </Staff>
  );
}
function Demo() {
  const more = useRef<HTMLDetailsElement>(null);
  const [modal, open] = useState("");
  const [busy, set] = useState(false);
  const [name, label] = useState("");
  const [error, fail] = useState<unknown>();
  const client = useQueryClient();
  useEffect(() => {
    function dismiss(event: MouseEvent) {
      if (
        !modal &&
        more.current &&
        !more.current.contains(event.target as Node)
      )
        more.current.open = false;
    }
    document.addEventListener("click", dismiss, true);
    return () => document.removeEventListener("click", dismiss, true);
  }, [modal]);
  async function apply() {
    set(true);
    fail(null);
    try {
      if (modal === "시험 자료 초기화") {
        const d = await result(
          api.POST("/api/v1/demo/reset", { params: { header: csrf } }),
        );
        toast(`초기화 완료 (${formatNumber(d.took_ms)}ms)`);
        await client.resetQueries({ queryKey: ["reports"] });
        await client.invalidateQueries({ queryKey: ["metrics"] });
      } else {
        await result(
          api.POST("/api/v1/demo/device", {
            params: { header: csrf },
            body: { label: name },
          }),
        );
        toast("팀 기기로 등록했습니다");
      }
      if (more.current) more.current.open = false;
      open("");
    } catch (e) {
      fail(e);
    } finally {
      set(false);
    }
  }
  return (
    <div className="row">
      <details
        ref={more}
        className="more"
        onBlur={(e) => {
          if (
            !modal &&
            e.relatedTarget &&
            !e.currentTarget.contains(e.relatedTarget)
          )
            e.currentTarget.open = false;
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && !modal) {
            e.currentTarget.open = false;
            e.currentTarget.querySelector("summary")?.focus();
          }
        }}
      >
        <summary className="btn">더 보기</summary>
        <div className="menu">
          {["이 기기를 팀 기기로", "시험 자료 초기화"].map((v) => (
            <WriteButton
              key={v}
              onClick={() => {
                fail(null);
                open(v);
              }}
            >
              {v}
            </WriteButton>
          ))}
        </div>
      </details>
      {modal && (
        <Dialog title={modal} close={() => open("")}>
          {modal === "시험 자료 초기화" ? (
            <p>시험 자료를 처음 상태로 돌릴까요?</p>
          ) : (
            <Field
              label="기기 이름"
              maxLength={30}
              value={name}
              onChange={(e) => label(e.target.value)}
            />
          )}
          {error != null && <ErrorState error={error} />}
          <WriteButton
            className="primary"
            busy={busy}
            disabled={modal !== "시험 자료 초기화" && !name.trim()}
            onClick={apply}
          >
            확인
          </WriteButton>
        </Dialog>
      )}
    </div>
  );
}
const filter = (zone: string) => updateView({ zone });
const chooseArea = (area: keyof typeof areaOptions) =>
  updateView({ area, zone: undefined });
const queueLabels = {
  pending: "처리할 것",
  escalated: "지자체 이관",
  replied: "회신 완료",
  all: "전체",
};
const types = { all: "전체", ...category };
const desktop = () => matchMedia("(min-width:1200px) and (min-height:640px)");
function subscribe(notify: () => void) {
  const media = desktop();
  media.addEventListener("change", notify);
  return () => media.removeEventListener("change", notify);
}
function ReportList({
  items,
  render,
  empty,
}: React.ComponentProps<typeof List> & { empty?: React.ReactNode }) {
  const fixed = useSyncExternalStore(
    subscribe,
    () => desktop().matches,
    () => false,
  );
  const [limit, more] = useState(20);
  const [scroll, setScroll] = useState<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!scroll) return;
    const frame = scroll.parentElement!;
    const update = () => {
      const {
        clientHeight,
        scrollHeight,
        scrollTop,
        offsetWidth,
        clientWidth,
      } = scroll;
      const range = scrollHeight - clientHeight;
      frame.toggleAttribute("data-more", range - scrollTop > 1);
      // Overlay scrollbars take up no layout space and disappear when idle.
      const overlay = range > 1 && offsetWidth === clientWidth;
      frame.toggleAttribute("data-overlay", overlay);
      if (overlay) {
        const height = Math.max(24, clientHeight ** 2 / scrollHeight);
        const progress = Math.min(1, Math.max(0, scrollTop / range));
        frame.style.setProperty("--thumb-height", `${height}px`);
        frame.style.setProperty(
          "--thumb-top",
          `${(clientHeight - height) * progress}px`,
        );
      }
    };
    const observer = new ResizeObserver(update);
    observer.observe(scroll);
    observer.observe(scroll.firstElementChild!);
    scroll.addEventListener("scroll", update);
    return () => {
      scroll.removeEventListener("scroll", update);
      observer.disconnect();
    };
  }, [scroll]);
  return (
    <div className="report-window">
      <div className="report-scroll" ref={setScroll}>
        <div>
          {empty ?? (
            <List
              items={fixed ? items : items.slice(0, limit)}
              render={render}
              scrollParent={fixed ? (scroll ?? undefined) : undefined}
            />
          )}
          {!fixed && items.length > limit && (
            <Button className="load-more" onClick={() => more(limit + 20)}>
              더 보기 ({formatNumber(limit)} / {formatNumber(items.length)}건)
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
function Overview({ me, nonce }: { me: S["Me"]; nonce: string }) {
  const { area: selected, id, inspect, query } = useView(me);
  const area = query.get("area") === "all" ? "all" : selected;
  const kind = keys(types).find((k) => k === query.get("category")) ?? "all";
  const selectQueue = (status: string) => updateView({ status, gu: undefined });
  const synthetic = query.get("synthetic") !== "0";
  const demo = !me.read_only && me.role === "ops" && me.demo_mode;
  const mapEnabled = canShowMap(me);
  const q = useReports(me, { include_synthetic: synthetic }, true);
  // 지표는 고른 상권 값이 기본. "전체 상권 합계"로 바꾼 것은 그 상권을 보는 동안만 유지한다.
  const [wholeFor, setWholeFor] = useState<string | null>(null);
  const mScope = metricsScope(area, wholeFor === area);
  const metrics = useQuery({
    queryKey: ["metrics", synthetic, mScope],
    queryFn: () =>
      result(
        api.GET("/api/v1/metrics/summary", {
          params: {
            query: {
              include_synthetic: synthetic,
              ...(mScope === "all" ? {} : { area: mScope as S["AreaId"] }),
            },
          },
        }),
      ),
    refetchInterval: interval(me.poll.ops_ms),
  });
  const places = useQuery({ queryKey: ["areas"], queryFn: getAreas });
  const h = useQuery({
    queryKey: ["health"],
    queryFn: () => result(api.GET("/api/health")),
    refetchInterval: interval(me.poll.signal_ms),
  });
  const a = places.data?.areas.find((a) => a.id === area);
  const zone = a?.zones.find((z) => z.id === query.get("zone"));
  const rows =
    q.data?.items.filter((x) => area === "all" || x.area_id === area) ?? [];
  const lists = queues(rows, zone?.id ?? "", kind);
  // 현황 공유 문구도 화면 목록과 같은 집계(구역·유형 필터 없이 상권 전체)를 쓴다.
  const whole = queues(rows, "", "all");
  // 사용자가 탭을 고르지 않았고 처리할 것이 0인데 전체가 있으면 '전체'를 먼저 보여 준다.
  const emptyPending =
    !query.has("status") &&
    !query.has("gu") &&
    me.role !== "gu" &&
    !whole.pending.length &&
    !!whole.all.length;
  const queue =
    keys(queueLabels).find((k) => k === query.get("status")) ??
    (query.get("gu") === "1" || (!query.has("gu") && me.role === "gu")
      ? "escalated"
      : query.get("gu") === "0" || emptyPending
        ? "all"
        : "pending");
  const visible = lists[queue];
  const cut = truncation(q.data);
  const basis = cut ? ` (최근 ${formatNumber(cut.shown)}건 기준)` : "";
  const shareCounts = q.data
    ? {
        all: whole.all.length,
        pending: whole.pending.length,
        urgent: whole.pending.filter((r) => r.urgency === "urgent").length,
        escalated: whole.escalated.length,
        replied: whole.replied.length,
        synthetic,
        truncated: cut,
      }
    : undefined;
  // Check the full queue only when excluding synthetic reports left this area empty.
  const unfiltered = useReports(
    me,
    { include_synthetic: true },
    true,
    !synthetic && !!q.data && !rows.length,
  );
  const total = synthetic ? q.data : unfiltered.data;
  const noReports =
    !rows.length &&
    total &&
    total.items.length >= total.counts.all &&
    !total.items.some((x) => area === "all" || x.area_id === area);
  const ready = !!q.data && (!query.has("zone") || !!places.data);
  const pending =
    h.isPending || q.isPending || metrics.isPending || places.isPending;
  const alerts =
    q.data?.zone_alerts.filter(
      (x) => area === "all" || a?.zones.some((z) => z.id === x.zone_id),
    ) ?? [];
  // Report one shared outage, but keep partial failures next to their own data.
  const outage =
    !q.data &&
    !metrics.data &&
    !places.data &&
    q.error &&
    q.error.message === metrics.error?.message &&
    q.error.message === places.error?.message;
  const healthy =
    !h.error &&
    !places.error &&
    !q.error &&
    !metrics.error &&
    h.data?.status === "ok";
  const updated = clock(q.data?.server_time ?? me.server_time);
  const syntheticCount = metrics.data
    ? formatNumber(metrics.data.synthetic_count)
    : "—";
  return (
    <main
      className="ops overview"
      data-guest-gu={(me.read_only && me.role === "gu") || undefined}
    >
      <div className="row between toolbar">
        <div className="row">
          <h1>운영 현황</h1>
          <Select
            label="상권"
            value={area}
            options={[...me.area_ids, "all"]}
            labels={areaOptions}
            {...areaGroups(me.area_ids)}
            onChange={chooseArea}
          />
          <div className="refresh-status" role="status">
            <span
              className={
                "health " + (pending ? "weekly" : healthy ? "ok" : "check")
              }
            >
              {pending
                ? "자료 확인 중"
                : healthy
                  ? "자료 정상"
                  : q.data
                    ? "자료 지연"
                    : "자료 연결 확인 필요"}
            </span>
            {!pending && q.data && <small>{updated} 갱신</small>}
          </div>
          {areaSource(area) && (
            <span className="source-badge" data-tone={area.startsWith("yj-") ? "yj" : "live"}>
              {areaSource(area)}
            </span>
          )}
          {areaSource(area) && <WhyLive />}
        </div>
        <div className="row tools">
          {me.features.report_narrative && (
            <PeriodReport
              now={q.data?.server_time ?? me.server_time}
              places={places.data?.areas.length}
            />
          )}
          {demo && <Demo />}
          {me.role !== "duty" && (
            <Share
              key={me.read_only ? area : undefined}
              area={area}
              counts={shareCounts}
            />
          )}
          <Alerts me={me} select={inspect} />
        </div>
      </div>
      {area !== "all" && <AreaDuty me={me} area={area} />}
      {outage && (
        <ErrorState
          error={q.error}
          retry={() => {
            for (const query of [q, metrics, places, h]) void query.refetch();
          }}
        />
      )}
      <div className="panels">
        <section className="panel queue">
          <div className="row between">
            <h2 aria-live="polite">
              민원{ready ? ` ${formatNumber(visible.length)}건${basis}` : ""}
            </h2>
            <div className="row">
              <small>유형</small>
              <Select
                below
                label="유형"
                options={keys(types)}
                labels={types}
                value={kind}
                onChange={(category) =>
                  updateView({
                    category: category === "all" ? undefined : category,
                  })
                }
              />
            </div>
          </div>
          <Tabs
            items={Object.fromEntries(
              keys(queueLabels).map((k) => [
                k,
                `${queueLabels[k]} ${ready ? formatNumber(lists[k].length) : "—"}`,
              ]),
            )}
            value={queue}
            onSelect={selectQueue}
          />
          {cut && (
            <Banner>
              민원이 전체 {formatNumber(cut.total)}건이라 최근{" "}
              {formatNumber(cut.shown)}건만 불러왔어요. 아래 건수와 빈 화면은
              이 범위 기준이에요.
            </Banner>
          )}
          {zone && (
            <div className="row between queue-scope">
              <small title={zone.name}>{shortZone(zone.name)}</small>
              <Button onClick={() => filter("")}>구역 선택 해제</Button>
            </div>
          )}
          {alerts.map((x) => (
            <Banner tone="red" key={x.zone_id}>
              {shortZone(x.zone_name)} 10분에 {formatNumber(x.count_10m)}건
            </Banner>
          ))}
          {!outage && (!q.data || q.error) && <Wait q={q} />}
          {ready && q.data && (
            <ReportList
              key={[area, zone?.id, kind, queue, synthetic].join(":")}
              empty={
                noReports ? (
                  <FirstReport
                    scope={area}
                    area={!me.read_only && me.role === "ops" ? area : undefined}
                  />
                ) : queue === "pending" && !visible.length ? (
                  <div className="queue-empty">
                    <EmptyState>
                      {whole.all.length
                        ? `지금 처리할 민원은 없어요${basis}. ${area === "all" ? "전체 상권" : "이 상권"} 민원 ${formatNumber(whole.all.length)}건은 모두 회신했거나 지자체로 넘겼어요.`
                        : `지금 처리할 민원이 없어요${basis}`}
                    </EmptyState>
                    <Button onClick={() => selectQueue("all")}>
                      {whole.all.length
                        ? `전체 ${formatNumber(whole.all.length)}건 보기`
                        : "전체 보기"}
                    </Button>
                  </div>
                ) : !visible.length ? (
                  <EmptyState>
                    {queue === "escalated"
                      ? "지자체 이관한 민원이 없습니다"
                      : queue === "replied"
                        ? "회신을 마친 민원이 없습니다"
                        : "조건에 맞는 민원이 없습니다"}
                  </EmptyState>
                ) : undefined
              }
              items={visible}
              render={(r) => (
                <ReportCard
                  r={r}
                  select={inspect}
                  demo={demo}
                  now={q.data.server_time}
                />
              )}
            />
          )}
        </section>
        <section className="panel stack area-panel" data-area={area} data-map={mapEnabled}>
          <MapPanel
            key={area}
            enabled={mapEnabled}
            area={a}
            all={area === "all" ? places.data?.areas : undefined}
            chooseArea={chooseArea}
            nonce={nonce}
            me={me}
            zone={zone?.id ?? ""}
            filter={filter}
            rows={q.data ? rows : undefined}
            partial={!!cut}
          >
            {!places.data ? (
              <>
                <h2>{area === "all" ? "상권별 현황" : "구역별 현황"}</h2>
                {!outage && <Wait q={places} />}
              </>
            ) : !a ? (
              <EmptyState>구역 자료가 없습니다</EmptyState>
            ) : (
              <Skeleton />
            )}
          </MapPanel>
        </section>
        <section className="panel stack metrics">
          <div className="row between">
            <h2>
              {metricsTitle(
                mScope,
                places.data?.areas.length,
                metrics.data
                  ? Math.ceil((Date.parse(metrics.data.to) - Date.parse(metrics.data.from)) / 86400000)
                  : undefined,
              )}
            </h2>
            {area !== "all" && (
              <button
                type="button"
                className="btn"
                onClick={() => setWholeFor(wholeFor === area ? null : area)}
              >
                {mScope === "all" ? `${areaOptions[area]} 값 보기` : "전체 상권 합계 보기"}
              </button>
            )}
            <div className="row synthetic">
              <label>
                <input
                  type="checkbox"
                  aria-label={`가상 민원 ${syntheticCount}건 포함`}
                  checked={synthetic}
                  onChange={(e) =>
                    updateView({
                      synthetic: e.target.checked ? undefined : "0",
                    })
                  }
                />{" "}
                가상 민원 포함
              </label>
              <details className="help">
                <summary aria-label="가상 민원 안내">ⓘ</summary>
                <p>
                  가상 민원 {syntheticCount}건은 시험을 위해 만든 자료입니다.
                  선택을 풀면 민원 목록과 지표에서 빠집니다.
                </p>
              </details>
            </div>
          </div>
          {metrics.data && (
            <MetaList
              items={[
                ["민원", `${formatNumber(metrics.data.received)}건`],
              ]}
            />
          )}
          {!outage && (!metrics.data || metrics.error) && <Wait q={metrics} />}
          {metrics.data && (
            <Metrics d={metrics.data} actions={me.features.actions} />
          )}
        </section>
      </div>
      {id && (
        <Drawer title="민원 상세" close={() => inspect("")}>
          <Detail
            me={me}
            id={id}
            statusPath={rows.find((r) => r.id === id)?.demo_status_path}
          />
        </Drawer>
      )}
    </main>
  );
}
function ratioText(v: S["Ratio"]) {
  return v.den ? `${formatNumber(v.den)}건 중 ${formatNumber(v.num)}건` : "—";
}
function RatioValue({ value: v }: { value: S["Ratio"] }) {
  return (
    <div className="ratio-value">
      <b>{v.den ? `${Math.round((100 * v.num) / v.den)}%` : "—"}</b>
      <small>{v.den ? ratioText(v) : "집계 대상 없음"}</small>
    </div>
  );
}
function Missing({ reason = "집계 자료 없음" }: { reason?: string }) {
  return (
    <div className="ratio-value">
      <b>—</b>
      <small>{reason}</small>
    </div>
  );
}
function PeriodReport({ now, places }: { now: string; places?: number }) {
  const [open, setOpen] = useState(false);
  const query = lastWeek(now);
  const { data, error } = useQuery({
    queryKey: ["metrics", "report", query],
    queryFn: ({ signal }) =>
      result(api.GET("/api/v1/metrics/report", { params: { query }, signal })),
    staleTime: 5 * 60_000,
  });
  if (error) return null;
  if (!data) return <span className="report-placeholder" aria-hidden="true" />;
  const { metrics, narrative, narrative_checked } = data;
  return (
    <>
      <Button aria-haspopup="dialog" onClick={() => setOpen(true)}>
        최근 7일 리포트
      </Button>
      {open && (
        <Dialog
          title={
            <span className="week-period">
              <span className="sr-only">최근 7일 리포트 </span>
              <time dateTime={query.from}>
                {formatTime(query.from, "date", now)}
              </time>
              {" ~ "}
              <time dateTime={query.to}>
                {formatTime(query.to, "date", now)}
              </time>
            </span>
          }
          close={() => setOpen(false)}
        >
          <MetaList
            items={[
              ["기간", "7일"],
              [
                "범위",
                places
                  ? `상권 ${formatNumber(places)}곳 합계 (고른 상권과 상관없음)`
                  : "전체 상권",
              ],
              [
                "가상 민원",
                metrics.include_synthetic
                  ? `${formatNumber(metrics.synthetic_count)}건 포함`
                  : null,
              ],
            ]}
          />
          <Table
            head={["지표", { label: "값", align: "start" }]}
            rows={[
              [
                "접수",
                metrics.received != null ? (
                  <b key="count">{formatNumber(metrics.received)}건</b>
                ) : (
                  <Missing key="missing" />
                ),
              ],
              [
                "처리율",
                metrics.processed ? (
                  <RatioValue key="processed" value={metrics.processed} />
                ) : (
                  <Missing key="missing" />
                ),
              ],
              [
                "24시간 안 회신",
                metrics.reply_within_24h ? (
                  <RatioValue key="reply" value={metrics.reply_within_24h} />
                ) : (
                  <Missing key="missing" />
                ),
              ],
              [
                "첫 회신 중앙값",
                metrics.first_reply_min?.n &&
                metrics.first_reply_min.p50 != null ? (
                  <b key="median">{duration(metrics.first_reply_min.p50)}</b>
                ) : (
                  <Missing key="missing" reason="회신 기록 없음" />
                ),
              ],
            ]}
          />
          {!!metrics.by_category?.length && (
            <Bars
              categories
              name="민원이 많은 유형"
              values={[...metrics.by_category]
                .sort((a, b) => b.count - a.count)
                .slice(0, 3)
                .map((x) => [category[x.category], x.count])}
            />
          )}
          {narrative_checked === true && narrative?.trim() && (
            <section>
              <h3>요약</h3>
              <ul>
                {narrative
                  .trim()
                  .split(/(?<=[.!?。])\s+|\n+/)
                  .map((sentence, index) => (
                    <li key={index}>
                      {sentence
                        .split(
                          /(\d+건 중 \d+건|\d+월 \d+일|\d+시간 \d+분|[\d,]+(?:\.\d+)?(?:건|%|분|시간))/g,
                        )
                        .map((part, i) =>
                          i % 2 ? (
                            <span className="unit" key={i}>
                              {formatUnits(part)}
                            </span>
                          ) : (
                            part
                          ),
                        )}
                    </li>
                  ))}
              </ul>
              <small>숫자는 위 표와 대조해 확인했습니다</small>
            </section>
          )}
        </Dialog>
      )}
    </>
  );
}
function Ratio({
  name,
  value: v,
  percent = false,
}: {
  name: string;
  value: S["Ratio"];
  percent?: boolean;
}) {
  return (
    <div className="ratio">
      <small>{name}</small>
      {percent || !v.den ? <RatioValue value={v} /> : <b>{ratioText(v)}</b>}
    </div>
  );
}
function Metrics({ d, actions }: { d: S["MetricsSummary"]; actions: boolean }) {
  const [all, show] = useState(false);
  const spots = d.hotspots.map((x, i) => (
    <div className="spot" key={i}>
      <span title={x.zone_name}>{shortZone(x.zone_name)}</span>
      <Badge>{category[x.category]}</Badge>
      <b>{formatNumber(x.count)}건</b>
    </div>
  ));
  return (
    <>
      <div className="ratios">
        <Ratio name="처리율" value={d.processed} percent />
        <Ratio name="24시간 안 회신" value={d.reply_within_24h} percent />
        <div className="ratio">
          <small>첫 회신 중앙값</small>
          {d.first_reply_min.n && d.first_reply_min.p50 != null ? (
            <b>{duration(d.first_reply_min.p50)}</b>
          ) : (
            <b>
              —<small>회신 기록 없음</small>
            </b>
          )}
        </div>
        {actions && (
          <Ratio name="예방 조치 이행률" value={d.action_completion} />
        )}
      </div>
      <Bars
        categories
        name="유형별 민원"
        values={d.by_category.map((x) => [category[x.category], x.count])}
      />
      <Bars
        name="시간대별 민원"
        values={d.by_hour.map((x) => [String(x.hour), x.count])}
      />
      <section className="hotspots">
        <div className="row between">
          <h3>
            반복 지점 <small>같은 구역·유형 7일 안 3건 이상</small>
          </h3>
          {spots.length > 3 && (
            <Button onClick={() => show(true)}>전체 보기</Button>
          )}
        </div>
        {spots.length ? (
          <div className="spot-list">{spots.slice(0, 5)}</div>
        ) : (
          <small>반복 지점 없음</small>
        )}
        {all && (
          <Drawer title="반복 지점" close={() => show(false)}>
            <div className="spot-list">{spots}</div>
          </Drawer>
        )}
      </section>
    </>
  );
}
