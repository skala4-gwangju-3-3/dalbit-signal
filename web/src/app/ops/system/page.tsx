"use client";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { dateTime, interval } from "@/lib/time";
import { systems, areas, fresh } from "@/lib/labels";
import { Staff } from "@/components/staff";
import { Card, Table, Wait } from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["ops"]}>{(me) => <System ms={me.poll.signal_ms} />}</Staff>
  );
}
function System({ ms }: { ms: number }) {
  const q = useQuery({
    queryKey: ["system"],
    queryFn: () => result(api.GET("/api/v1/ops/status")),
    refetchInterval: interval(ms),
  });
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => result(api.GET("/api/health")),
    refetchInterval: interval(ms),
  });
  const d = q.data;
  return (
    <main className="wrap stack">
      <h1>시스템 상태</h1>
      {health.data ? (
        <p>
          서비스 {health.data.status === "ok" ? "정상" : "일부 저하"} ·{" "}
          {dateTime(health.data.server_time)}
        </p>
      ) : (
        <Wait q={health} />
      )}
      {!d ? (
        <Wait q={q} />
      ) : (
        <>
          <div className="three">
            <Card>
              <h2>AI · {systems[d.ai.mode] ?? "확인 중"}</h2>
              <p>
                오늘 {d.ai.today_calls}회 · 캐시 {d.ai.cache_hits_today}회 ·
                대체 {d.ai.fallback_today}회
              </p>
            </Card>
            <Card>
              <h2>비용 / 상한</h2>
              <p>
                ${d.ai.today_cost_usd} / ${d.ai.cap_usd}
              </p>
            </Card>
            <Card>
              <h2>속도 제한 · {systems[d.rate_limit.profile]}</h2>
              <p>
                10분간 차단 {d.rate_limit.blocked_10m}건 · 새로 읽기 간격{" "}
                {d.poll_scale}배
              </p>
            </Card>
          </div>
          <h2>수집 자료</h2>
          <Table
            head={["자료", "마지막 수집", "자료 시각", "상태", "연속 실패"]}
            numeric={[1, 2, 4]}
            rows={d.collector.map((x) => [
              [x.area_id && areas[x.area_id], systems[x.source]].join(" "),
              dateTime(x.last_fetched_at),
              dateTime(x.last_data_time),
              fresh[x.freshness],
              x.fail_streak,
            ])}
          />
          <h2>예약 작업</h2>
          <Table
            head={["작업", "마지막 실행", "결과"]}
            numeric={[1]}
            rows={d.cron.map((x, i) => [
              systems[x.job] ?? `예약 작업 ${i + 1}`,
              dateTime(x.last_run_at),
              systems[x.last_status ?? ""] ?? "확인 중",
            ])}
          />
        </>
      )}
    </main>
  );
}
