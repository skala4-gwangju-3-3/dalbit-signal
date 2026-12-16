"use client";
import dynamic from "next/dynamic";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import MapPanel from "./map-loader";
import { api, csrf, result, getAreas } from "@/lib/api/client";
import { type S, category } from "@/lib/labels";
import { interval, clock, lastWeek } from "@/lib/time";
import { Staff, Labels, AreaSelect, useReports } from "@/components/staff";
import { List } from "@/components/list";
import { Detail, useAction } from "@/components/detail";
import {
  Button,
  Banner,
  Field,
  Dialog,
  Drawer,
  Table,
  Wait,
  Countdown,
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
  const [modal, open] = useState("");
  const [busy, set] = useState(false);
  const [name, label] = useState("");
  const [error, fail] = useState<unknown>();
  const [msg, say] = useState("");
  const client = useQueryClient();
  async function apply() {
    set(true);
    fail(null);
    try {
      if (modal === "시연 초기화") {
        const d = await result(
          api.POST("/api/v1/demo/reset", { params: { header: csrf } }),
        );
        say(`초기화 완료 · ${d.took_ms}ms`);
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
      {["시연 초기화", "이 기기를 팀 기기로"].map((v) => (
        <Button key={v} onClick={() => open(v)}>
          {v}
        </Button>
      ))}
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
function Age({ r }: { r: S["ReportCore"] }) {
  const { params, act, busy, error } = useAction(r.id);
  return (
    <div className="row age">
      {([1200, 1441, 0] as const).map((minutes, i) => (
        <Button
          busy={busy}
          key={i}
          onClick={() =>
            act(() =>
              result(
                api.POST("/api/v1/demo/reports/{id}/age", {
                  params,
                  body: { minutes },
                }),
              ),
            )
          }
        >
          {["+20시간", "+24시간", "되돌리기"][i]}
        </Button>
      ))}
      {r.demo_status_path?.startsWith("/s/") && (
        <a target="_blank" rel="noreferrer" href={r.demo_status_path}>
          신고자 화면 열기
        </a>
      )}
      {error != null && <ErrorState error={error} />}
    </div>
  );
}
function Overview({ me, nonce }: { me: S["Me"]; nonce: string }) {
  const [area, select] = useState(me.area_ids[0]);
  const [zone, filter] = useState("");
  const [gu, guOnly] = useState(me.role === "gu");
  const [id, inspect] = useState("");
  const [synthetic, toggle] = useState(true);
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
  const rows = q.data?.items.filter((x) => x.area_id === area) ?? [];
  const visible = rows.filter(
    (x) => (!zone || x.zone_id === zone) && (!gu || x.status === "escalated"),
  );
  const alerts = q.data?.zone_alerts ?? [];
  return (
    <main className="ops">
      <div className="row between toolbar">
        <div className="row">
          <h1>운영 현황</h1>
          <AreaSelect
            value={area}
            change={(v) => {
              select(v);
              filter("");
            }}
            me={me}
          />
          <small
            className={"health " + (h.data?.status === "ok" ? "ok" : "check")}
          >
            {!h.data && !h.error
              ? "확인 중"
              : h.data?.status === "ok"
                ? "정상"
                : "일부 저하"}{" "}
            · {clock(q.data?.server_time ?? me.server_time)}
          </small>
          {me.features.report_narrative && (
            <PeriodReport now={q.data?.server_time ?? me.server_time} />
          )}
        </div>
        {demo && <Demo />}
      </div>
      <div className="panels">
        <section className="panel">
          <div className="row between">
            <h2 aria-live="polite">신고 {visible.length}건</h2>
            <label>
              <input
                type="checkbox"
                checked={gu}
                onChange={(e) => guOnly(e.target.checked)}
              />{" "}
              자치구 인계
            </label>
          </div>
          {zone && <Button onClick={() => filter("")}>구역 선택 해제</Button>}
          {alerts.map((x) => (
            <Banner tone="red" key={x.zone_id}>
              {x.zone_name} 10분에 {x.count_10m}건
            </Banner>
          ))}
          {(!q.data || q.error) && <Wait q={q} />}
          {q.data && (
            <List
              items={visible}
              render={(r) => {
                const ack = r.deadlines.ack;
                const deadline =
                  ack.state !== "done" &&
                  ack.remaining_s < r.deadlines.reply.remaining_s
                    ? ack
                    : r.deadlines.reply;
                return (
                  <>
                    <Button className="record" onClick={() => inspect(r.id)}>
                      <span className="row between">
                        <b>{r.public_code}</b>
                        <small>{r.zone_name}</small>
                      </span>
                      <Labels r={r} />
                      <span className="row between">
                        <small>{clock(r.created_at)} 접수</small>
                        <span>
                          {deadline === ack ? "열람" : "회신"}{" "}
                          <Countdown deadline={deadline} />
                        </span>
                      </span>
                    </Button>
                    {demo && r.is_demo_case && <Age r={r} />}
                  </>
                );
              }}
            />
          )}
        </section>
        <section className="panel stack area-panel">
          <h2>구역별 현황</h2>
          <MapPanel
            area={q.data || q.error ? a : undefined}
            nonce={nonce}
            me={me}
            zone={zone}
            filter={filter}
            rows={rows}
          >
            {!places.data ? (
              <Wait q={places} />
            ) : !a ? (
              <EmptyState>구역 자료가 없습니다</EmptyState>
            ) : (
              <Skeleton />
            )}
          </MapPanel>
        </section>
        {(q.data || q.error) && (
          <section className="panel stack">
            <h2>전체 상권 지표</h2>
            <label>
              <input
                type="checkbox"
                checked={synthetic}
                onChange={(e) => toggle(e.target.checked)}
              />{" "}
              가상 신고 {metrics.data?.synthetic_count ?? "—"}건(합성데이터)
              포함
            </label>
            {(!metrics.data || metrics.error) && <Wait q={metrics} />}
            {metrics.data && (
              <Metrics d={metrics.data} actions={me.features.actions} />
            )}
          </section>
        )}
      </div>
      {id && (
        <Drawer title="신고 상세" close={() => inspect("")}>
          <Detail me={me} id={id} />
        </Drawer>
      )}
    </main>
  );
}
function ratioText(v: S["Ratio"]) {
  return v.den ? `${v.den}건 중 ${v.num}건` : "자료 없음";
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
              가상 신고 {metrics.synthetic_count}건(합성데이터) 포함
            </small>
          )}
          <Table
            head={["지표", "건수"]}
            numeric={[1]}
            rows={[
              ["접수", `${metrics.received}건`],
              ["처리율", ratioText(metrics.processed)],
              ["24시간 안 회신", ratioText(metrics.reply_within_24h)],
            ]}
          />
          {narrative_checked === true && narrative?.trim() && (
            <section>
              <h3>자동 요약 · 숫자 대조 통과</h3>
              <p>
                {narrative.split(/(\d+건 중 \d+건|\d+월 \d+일|\d+시간 \d+분)/g).map((part, i) =>
                  i % 2 ? <span className="unit" key={i}>{part}</span> : part,
                )}
              </p>
            </section>
          )}
        </Dialog>
      )}
    </>
  );
}
function Ratio({ name, value: v }: { name: string; value: S["Ratio"] }) {
  return (
    <div className="ratio">
      <small>{name}</small>
      <b>{ratioText(v)}</b>
    </div>
  );
}
function Metrics({ d, actions }: { d: S["MetricsSummary"]; actions: boolean }) {
  return (
    <>
      <div className="ratios">
        <Ratio name="처리율" value={d.processed} />
        <Ratio name="24시간 안 회신" value={d.reply_within_24h} />
        <div className="ratio">
          <small>첫 회신 중앙값</small>
          <b>
            {d.first_reply_min.n ? d.first_reply_min.p50 + "분" : "자료 없음"}
          </b>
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
      <h3>반복 지점</h3>
      {d.hotspots.length ? (
        d.hotspots.map((x, i) => (
          <small key={i}>
            {x.zone_name} · {category[x.category]} {x.count}건
          </small>
        ))
      ) : (
        <small>자료 없음</small>
      )}
    </>
  );
}
