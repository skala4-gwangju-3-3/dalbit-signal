"use client";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { clock, day, interval } from "@/lib/time";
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
              <h2>AI 오늘 · {systems[d.ai.mode] ?? "확인 중"}</h2>
              <p>
                호출 {d.ai.today_calls}회 · 캐시 {d.ai.cache_hits_today}회 ·
                대체 {d.ai.fallback_today}회
              </p>
            </Card>
            <Card>
              <h2>AI 비용 · 오늘 / 일일 상한</h2>
              <p>
                ${d.ai.today_cost_usd.toFixed(2)} / ${d.ai.cap_usd.toFixed(2)}
              </p>
            </Card>
            <Card>
              <h2>속도 제한 · {systems[d.rate_limit.profile]}</h2>
              <p>10분간 차단 {d.rate_limit.blocked_10m}건</p>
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
                  time(x.last_fetched_at),
                  time(x.last_data_time),
                  fresh[x.freshness],
                  x.fail_streak,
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
          <small>새로 읽기 간격 {d.poll_scale}배 · 한국 시각 기준</small>
        </>
      )}
    </main>
  );
}
