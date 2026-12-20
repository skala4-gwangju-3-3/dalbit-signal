"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { MetaList } from "@/components/meta-list";
import { formatTime, interval } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { type S } from "@/lib/labels";
import { systems, areas, yajangSources, isYajang, cronSummary } from "@/lib/ops-labels";
import { Staff } from "@/components/staff";
import { Badge, Button, Card, Dialog, Table, Wait } from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["ops"]}>{(me) => <System ms={me.poll.signal_ms} areaIds={me.area_ids} />}</Staff>
  );
}
type Collection = S["OpsStatus"]["collector"][number];
function collectionStatus(x: Collection) {
  if (x.source === "sdot")
    return <span className="health weekly">주간 자료</span>;
  if (x.fail_streak || x.freshness === "missing")
    return <span className="health failed">실패</span>;
  if (x.freshness === "fresh") return <span className="health ok">최신</span>;
  return (
    <span className="health check">
      {x.freshness === "replay" ? "재생 자료" : "지연"}
    </span>
  );
}
function FileDate({ iso }: { iso: string | null }) {
  const [open, show] = useState(false);
  if (iso) return formatTime(iso, "date");
  return (
    <div className="file-date">
      <Button
        aria-label="파일 기준일 안내"
        aria-haspopup="dialog"
        onClick={() => show(true)}
      >
        — ⓘ
      </Button>
      {open && (
        <Dialog title="파일 기준일 안내" close={() => show(false)}>
          <p>
            소음 센서는 주간 파일로 제공됩니다. 파일 기준일 정보가 없습니다.
          </p>
        </Dialog>
      )}
    </div>
  );
}
function System({ ms, areaIds }: { ms: number; areaIds: readonly S["AreaId"][] }) {
  const borrowed = areaIds.filter(isYajang);
  const refresh = interval(ms);
  const q = useQuery({
    queryKey: ["system"],
    queryFn: () => result(api.GET("/api/v1/ops/status")),
    refetchInterval: refresh,
  });
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => result(api.GET("/api/health")),
    refetchInterval: refresh,
  });
  const d = q.data;
  const cron = cronSummary(d?.cron_http);
  const time = (iso?: string | null) =>
    iso ? formatTime(iso, "relative", health.data?.server_time) : "—";
  return (
    <main className="ops system">
      <div className="row between">
        <h1>시스템 상태</h1>
        <small>
          {refresh
            ? `${formatNumber(refresh / 1000)}초마다 새로 고침`
            : "자동 새로 고침 꺼짐"}
        </small>
      </div>
      {health.error && <Wait q={health} />}
      {(!d || q.error) && <Wait q={q} />}
      {d && (
        <>
          <div className="stats">
            <Card>
              <h2>서비스 상태</h2>
              <p>
                {health.data && !health.error ? (
                  <span
                    className={
                      health.data.status === "ok" ? "health ok" : "health check"
                    }
                  >
                    {health.data.status === "ok" ? "정상" : "일부 저하"}
                  </span>
                ) : (
                  "확인 중"
                )}
              </p>
              {health.data && !health.error && (
                <small>{time(health.data.server_time)} 확인</small>
              )}
            </Card>
            <Card>
              <h2>AI 호출(오늘)</h2>
              <p>{formatNumber(d.ai.today_calls)}회</p>
              <MetaList
                items={[
                  ["저장해 둔 답 다시 씀", `${formatNumber(d.ai.cache_hits_today)}회`],
                  ["AI 없이 규칙으로 처리", `${formatNumber(d.ai.fallback_today)}회`],
                ]}
              />
              <small>위 두 줄은 호출과 따로 센 값이라 더해도 호출 횟수와 같지 않아요.</small>
            </Card>
            <Card>
              <h2>AI 비용(오늘)</h2>
              <p>${d.ai.today_cost_usd.toFixed(2)}</p>
              <small>일일 상한 ${d.ai.cap_usd.toFixed(2)}</small>
              {d.ai.cap_usd > 0 && (
                <progress
                  aria-label="일일 비용 상한 대비 사용액"
                  value={d.ai.today_cost_usd}
                  max={d.ai.cap_usd}
                />
              )}
            </Card>
            <Card>
              <h2>요청 차단(최근 10분)</h2>
              <p>{formatNumber(d.rate_limit.blocked_10m)}건</p>
              <small>짧은 시간에 요청이 너무 몰려 서버가 잠시 막은 횟수예요.</small>
            </Card>
          </div>
          <div className="system-tables">
            <Card>
              <h2>수집 자료</h2>
              <Table
                head={[
                  { label: "자료", width: "30%" },
                  "마지막 수집",
                  "자료 시각",
                  "상태",
                  { label: "실패 기록", align: "end" },
                ]}
                rows={[...d.collector.map((x) => [
                  x.area_id ? (
                    <span key="source" className="collector-name">
                      {areas[x.area_id]} <span>{systems[x.source]}</span>
                    </span>
                  ) : (
                    systems[x.source]
                  ),
                  x.source === "sdot" ? "주간 파일" : time(x.last_fetched_at),
                  x.source === "sdot" ? (
                    <FileDate key="date" iso={x.last_data_time} />
                  ) : (
                    time(x.last_data_time)
                  ),
                  collectionStatus(x),
                  x.fail_streak ? `${formatNumber(x.fail_streak)}번 연속` : "실패 기록 없음",
                ]),
                ...borrowed.map((id) => [
                  <span key={id} className="collector-name">
                    {areas[id]} <span>1기 · 직접 수집 안 함</span>
                  </span>,
                  "—",
                  "—",
                  <span key="s" className="health weekly">
                    {yajangSources[id]
                      ? `${yajangSources[id]} 자료 빌려 씀`
                      : "평소 패턴"}
                  </span>,
                  "실패 기록 해당 없음",
                ])]}
              />
            </Card>
            <Card>
              <h2>예약 작업</h2>
              {cron && (
                <p
                  data-testid="cron-http"
                  className={cron.warn ? "cron-http warn" : "cron-http"}
                  role={cron.warn ? "alert" : undefined}
                >
                  {cron.text}
                  {cron.warn && " — 호출이 모두 실패하고 있어요"}
                  {cron.purge && (
                    <>
                      <br />
                      체험 데이터 정리 실패 표시가 남아 있음
                    </>
                  )}
                </p>
              )}
              <Table
                head={[{ label: "작업", width: "36%" }, "마지막 실행", "결과"]}
                rows={d.cron.map((x) => [
                  systems[x.job] ?? "기타 예약 작업",
                  time(x.last_run_at),
                  <Badge
                    key="result"
                    tone={
                      x.last_status === "succeeded"
                        ? "green"
                        : x.last_status === "failed"
                          ? "red"
                          : ""
                    }
                  >
                    {systems[x.last_status ?? ""] ?? "확인 중"}
                  </Badge>,
                ])}
              />
            </Card>
          </div>
        </>
      )}
    </main>
  );
}
