"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { clock, day, interval } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { type S, systems, areas } from "@/lib/labels";
import { Staff } from "@/components/staff";
import { Button, Card, Dialog, Table, Wait } from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["ops"]}>{(me) => <System ms={me.poll.signal_ms} />}</Staff>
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
  if (iso) return day(iso).replaceAll("-", ".");
  return (
    <div className="file-date">
      —
      <Button
        aria-label="파일 기준일 안내"
        aria-haspopup="dialog"
        onClick={() => show(true)}
      >
        ⓘ
      </Button>
      {open && (
        <Dialog title="파일 기준일 안내" close={() => show(false)}>
          <p>소음 센서는 주간 파일로 제공됩니다. 파일 기준일 정보가 없습니다.</p>
        </Dialog>
      )}
    </div>
  );
}
function System({ ms }: { ms: number }) {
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
  function time(iso?: string | null) {
    if (!iso) return "—";
    return (
      (health.data && day(iso) === day(health.data.server_time)
        ? ""
        : day(iso).slice(5).replace("-", ".") + " ") + clock(iso)
    );
  }
  return (
    <main className="ops system">
      <h1>시스템 상태</h1>
      {(!health.data || health.error) && <Wait q={health} />}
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
                    {health.data.status === "ok" ? "서비스 정상" : "일부 저하"}{" "}
                    · {time(health.data.server_time)} 확인
                  </span>
                ) : (
                  "확인 중"
                )}
              </p>
            </Card>
            <Card>
              <h2>AI 오늘</h2>
              <p>
                <span className="sr-only">호출 </span>
                {formatNumber(d.ai.today_calls)}회 ·{" "}
                <span className="unit">
                  캐시 {formatNumber(d.ai.cache_hits_today)}회
                </span>{" "}
                ·{" "}
                <span className="unit">
                  대체 {formatNumber(d.ai.fallback_today)}회
                </span>
              </p>
            </Card>
            <Card>
              <h2>AI 비용 · 오늘 / 일일 상한</h2>
              <p>
                ${d.ai.today_cost_usd.toFixed(2)} / ${d.ai.cap_usd.toFixed(2)}
              </p>
            </Card>
            <Card>
              <h2>요청 제한 · 10분</h2>
              <p>차단 {formatNumber(d.rate_limit.blocked_10m)}건</p>
            </Card>
          </div>
          <div className="system-tables">
            <Card>
              <h2>수집 자료</h2>
              <Table
                head={["자료", "마지막 수집", "자료 시각", "상태", "연속 실패"]}
                numeric={[1, 2, 4]}
                rows={d.collector.map((x) => [
                  [x.area_id && areas[x.area_id], systems[x.source]].join(" "),
                  x.source === "sdot" ? "주간 파일" : time(x.last_fetched_at),
                  x.source === "sdot" ? (
                    <FileDate key="date" iso={x.last_data_time} />
                  ) : (
                    time(x.last_data_time)
                  ),
                  collectionStatus(x),
                  formatNumber(x.fail_streak),
                ])}
              />
            </Card>
            <Card>
              <h2>예약 작업</h2>
              <Table
                head={["작업", "마지막 실행", "결과"]}
                numeric={[1]}
                rows={d.cron.map((x) => [
                  systems[x.job] ?? x.job,
                  time(x.last_run_at),
                  systems[x.last_status ?? ""] ?? "확인 중",
                ])}
              />
            </Card>
          </div>
          <small>
            {refresh
              ? `${formatNumber(refresh / 1000)}초마다 새로 고침`
              : "자동 새로 고침 꺼짐"}{" "}
            · 한국 시각
          </small>
        </>
      )}
    </main>
  );
}
