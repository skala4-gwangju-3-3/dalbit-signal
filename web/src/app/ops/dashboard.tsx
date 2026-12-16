"use client";
import { useView, updateView } from "@/lib/view";
import dynamic from "next/dynamic";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, useRef, useEffect } from "react";
import MapPanel from "./map-loader";
import { api, csrf, result, getAreas } from "@/lib/api/client";
import { type S, category, areas } from "@/lib/labels";
import { interval, clock, duration, lastWeek } from "@/lib/time";
import { formatNumber, formatUnits } from "@/lib/number";
import { Staff, ReportCard, AreaSelect, useReports } from "@/components/staff";
import { List } from "@/components/list";
import { Detail } from "@/components/detail";
import {
  Button,
  Banner,
  Field,
  Dialog,
  Drawer,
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
  const [msg, say] = useState("");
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
      if (modal === "시연 초기화") {
        const d = await result(
          api.POST("/api/v1/demo/reset", { params: { header: csrf } }),
        );
        say(`초기화 완료 · ${formatNumber(d.took_ms)}ms`);
        await client.resetQueries({ queryKey: ["reports"] });
        await client.invalidateQueries({ queryKey: ["metrics"] });
      } else {
        await result(
          api.POST("/api/v1/demo/device", {
            params: { header: csrf },
            body: { label: name },
          }),
        );
        say("팀 기기로 등록했습니다");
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
      {msg && <span role="status">{msg}</span>}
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
          {["이 기기를 팀 기기로", "시연 초기화"].map((v) => (
            <Button
              key={v}
              onClick={() => {
                fail(null);
                open(v);
              }}
            >
              {v}
            </Button>
          ))}
        </div>
      </details>
      {modal && (
        <Dialog title={modal} close={() => open("")}>
          {modal === "시연 초기화" ? (
            <p>시연 신고를 처음 상태로 돌릴까요?</p>
          ) : (
            <Field
              label="기기 이름"
              maxLength={30}
              value={name}
              onChange={(e) => label(e.target.value)}
            />
          )}
          {error != null && <ErrorState error={error} />}
          <Button
            className="primary"
            busy={busy}
            disabled={modal !== "시연 초기화" && !name.trim()}
            onClick={apply}
          >
            확인
          </Button>
        </Dialog>
      )}
    </div>
  );
}
const filter = (zone: string) => updateView({ zone });
function ReportList({ items, render }: React.ComponentProps<typeof List>) {
  const [scroll, setScroll] = useState<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!scroll) return;
    const frame = scroll.parentElement!;
    const update = () => {
      const { clientHeight, scrollHeight, scrollTop, offsetWidth, clientWidth } =
        scroll;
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
          <List
            items={items}
            render={render}
            scrollParent={scroll ?? undefined}
          />
        </div>
      </div>
    </div>
  );
}
function Overview({ me, nonce }: { me: S["Me"]; nonce: string }) {
  const { area, id, inspect, query } = useView(me);
  const gu = query.has("gu") ? query.get("gu") === "1" : me.role === "gu";
  const synthetic = query.get("synthetic") !== "0";
  const demo = me.role === "ops" && me.demo_mode;
  const q = useReports(me, { include_synthetic: synthetic }, true);
  const metrics = useQuery({
    queryKey: ["metrics", synthetic],
    queryFn: () =>
      result(
        api.GET("/api/v1/metrics/summary", {
          params: { query: { include_synthetic: synthetic } },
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
  const zone = a?.zones.find((z) => z.id === query.get("zone"))?.id ?? "";
  const rows = q.data?.items.filter((x) => x.area_id === area) ?? [];
  const visible = rows.filter(
    (x) => (!zone || x.zone_id === zone) && (!gu || x.status === "escalated"),
  );
  const alerts =
    q.data?.zone_alerts.filter((x) =>
      a?.zones.some((z) => z.id === x.zone_id),
    ) ?? [];
  const healthy =
    !h.error && !q.error && !metrics.error && h.data?.status === "ok";
  const updated = clock(q.data?.server_time ?? me.server_time);
  const syntheticCount = metrics.data
    ? formatNumber(metrics.data.synthetic_count)
    : "—";
  return (
    <main className="ops">
      <div className="row between toolbar">
        <div className="row">
          <h1>운영 현황</h1>
          <AreaSelect
            value={area}
            change={(v) => {
              updateView({ area: v, zone: undefined });
            }}
            me={me}
          />
          <small className={"health " + (healthy ? "ok" : "check")}>
            {h.isPending || q.isPending
              ? "자료 확인 중"
              : healthy
                ? `자료 정상 · ${updated} 갱신`
                : q.data
                  ? `자료 지연 · 마지막 ${updated}`
                  : "자료 연결 확인 필요"}
          </small>
        </div>
        <div className="row tools">
          {me.features.report_narrative && (
            <PeriodReport now={q.data?.server_time ?? me.server_time} />
          )}
          {demo && <Demo />}
        </div>
      </div>
      <div className="panels">
        <section className="panel">
          <div className="row between">
            <div className="row">
              <h2 aria-live="polite">신고 {formatNumber(visible.length)}건</h2>
            </div>
            <label>
              <input
                type="checkbox"
                checked={gu}
                onChange={(e) =>
                  updateView({ gu: e.target.checked ? "1" : "0" })
                }
              />{" "}
              자치구 인계
            </label>
          </div>
          <small className="scope">
            {areas[area]} · 보관 전 목록
            {visible.some((r) => r.is_synthetic) && " · 가상 신고 포함"}
          </small>
          {zone && <Button onClick={() => filter("")}>구역 선택 해제</Button>}
          {alerts.map((x) => (
            <Banner tone="red" key={x.zone_id}>
              {x.zone_name} 10분에 {formatNumber(x.count_10m)}건
            </Banner>
          ))}
          {(!q.data || q.error) && <Wait q={q} />}
          {q.data && (
            <ReportList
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
        <section className="panel stack area-panel">
          <MapPanel
            key={area}
            area={q.data || q.error ? a : undefined}
            nonce={nonce}
            me={me}
            zone={zone}
            filter={filter}
            rows={rows}
          >
            {!places.data ? (
              <>
                <h2>구역별 현황</h2>
                <Wait q={places} />
              </>
            ) : !a ? (
              <EmptyState>구역 자료가 없습니다</EmptyState>
            ) : (
              <Skeleton />
            )}
          </MapPanel>
        </section>
        {(q.data || q.error) && (
          <section className="panel stack metrics">
            <div className="row between">
              <h2>전체 상권 지표</h2>
              <div className="row synthetic">
                <label>
                  <input
                    type="checkbox"
                    aria-label={`가상 신고 ${syntheticCount}건 포함`}
                    checked={synthetic}
                    onChange={(e) =>
                      updateView({
                        synthetic: e.target.checked ? undefined : "0",
                      })
                    }
                  />{" "}
                  가상 신고 포함
                </label>
                <details className="help">
                  <summary aria-label="가상 신고 안내">ⓘ</summary>
                  <p>
                    가상 신고 {syntheticCount}건은 시험을
                    위해 만든 자료입니다. 선택을 풀면 신고 목록과 지표에서
                    빠집니다.
                  </p>
                </details>
              </div>
            </div>
            {metrics.data && (
              <small className="scope">
                최근{" "}
                {formatNumber(
                  Math.ceil(
                    (Date.parse(metrics.data.to) - Date.parse(metrics.data.from)) /
                      86400000,
                  ),
                )}
                일 · 전체 상권 {formatNumber(metrics.data.received)}건
              </small>
            )}
            {(!metrics.data || metrics.error) && <Wait q={metrics} />}
            {metrics.data && (
              <Metrics d={metrics.data} actions={me.features.actions} />
            )}
          </section>
        )}
      </div>
      {id && (
        <Drawer title="신고 상세" close={() => inspect("")}>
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
function PeriodReport({ now }: { now: string }) {
  const [open, setOpen] = useState(false);
  const query = lastWeek(now);
  const { data, error } = useQuery({
    queryKey: ["metrics", "report", query],
    queryFn: ({ signal }) =>
      result(api.GET("/api/v1/metrics/report", { params: { query }, signal })),
    staleTime: 5 * 60_000,
  });
  if (!data || error) return null;
  const { metrics, narrative, narrative_checked } = data;
  return (
    <>
      <Button aria-haspopup="dialog" onClick={() => setOpen(true)}>
        최근 7일 리포트
      </Button>
      {open && (
        <Dialog title="최근 7일 리포트" close={() => setOpen(false)}>
          <p>
            전체 상권 · {query.from} ~ {query.to} (한국 시각)
          </p>
          {metrics.include_synthetic && (
            <small>
              가상 신고 {formatNumber(metrics.synthetic_count)}건(합성데이터) 포함
            </small>
          )}
          <Table
            head={["지표", "값"]}
            numeric={[1]}
            rows={[
              ["접수", `${formatNumber(metrics.received)}건`],
              [
                "처리율",
                <RatioValue key="processed" value={metrics.processed} />,
              ],
              [
                "24시간 안 회신",
                <RatioValue key="reply" value={metrics.reply_within_24h} />,
              ],
            ]}
          />
          {narrative_checked === true && narrative?.trim() && (
            <section>
              <h3>자동 요약 · 숫자 대조 통과</h3>
              <p>
                {narrative
                  .split(/(\d+건 중 \d+건|\d+월 \d+일|\d+시간 \d+분)/g)
                  .map((part, i) =>
                    i % 2 ? (
                      <span className="unit" key={i}>
                        {formatUnits(part)}
                      </span>
                    ) : (
                      formatUnits(part)
                    ),
                  )}
              </p>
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
      {percent || !v.den ? (
        <RatioValue value={v} />
      ) : (
        <b>{ratioText(v)}</b>
      )}
    </div>
  );
}
function Metrics({ d, actions }: { d: S["MetricsSummary"]; actions: boolean }) {
  const [all, show] = useState(false);
  const spots = d.hotspots.map((x, i) => (
    <div className="spot" key={i}>
      <span>
        {x.zone_name} · {category[x.category]}
      </span>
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
        name="유형별 신고"
        values={d.by_category.map((x) => [category[x.category], x.count])}
      />
      <Bars
        name="시간대별 신고"
        values={d.by_hour.map((x) => [String(x.hour), x.count])}
      />
      <section className="hotspots">
        <div className="row between">
          <h3>반복 지점</h3>
          {spots.length > 3 && (
            <Button onClick={() => show(true)}>전체 보기</Button>
          )}
        </div>
        {spots.length ? (
          <div className="spot-list">{spots.slice(0, 3)}</div>
        ) : (
          <small>반복된 신고가 없습니다</small>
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
