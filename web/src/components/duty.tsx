"use client";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { at, gapLabel, nextLabel, plus } from "@/lib/duty";
import { clock, day, interval } from "@/lib/time";
import type { S } from "@/lib/labels";

export function useDuty(me: S["Me"]) {
  return useQuery({
    queryKey: ["duty-now", me.user_id],
    queryFn: ({ signal }) => result(api.GET("/api/v1/duty/now", { signal })),
    refetchInterval: ({ state }) => {
      const poll = interval(me.poll.signal_ms);
      if (!poll || !state.data) return poll;
      // Wake at the next handover, even when the regular refresh is a minute away.
      const now = Date.parse(state.data.server_time);
      const edges = state.data.items.flatMap(({ current, next }) =>
        [current?.ends_at, next?.starts_at].flatMap((iso) =>
          iso ? [Date.parse(iso) - now] : [],
        ),
      );
      return Math.max(1000, Math.min(poll, ...edges.filter((ms) => ms > 0)));
    },
  });
}

export function AreaDuty({ me, area }: { me: S["Me"]; area: S["AreaId"] }) {
  const q = useDuty(me);
  const info = q.data?.items.find((a) => a.area_id === area);
  if (q.isPending)
    return (
      <div className="duty-strip" role="status">
        지금 상생지원단 확인 중…
        <a href={`/ops/duty?area=${area}`}>근무표 보기</a>
      </div>
    );
  if (q.error)
    return (
      <a href={`/ops/duty?area=${area}`}>
        지금 상생지원단을 불러오지 못했어요. 근무표 보기
      </a>
    );
  return info && q.data ? (
    <DutySummary info={info} now={q.data.server_time} link />
  ) : null;
}

export function DutySummary({
  info,
  now,
  link,
}: {
  info: S["DutyNowArea"];
  now: string;
  link?: boolean;
}) {
  const { current, next, roster_used, gaps, area_id } = info;
  const href = `/ops/duty?area=${area_id}`;
  return (
    <div className="duty-strip" aria-live="polite">
      {!roster_used ? (
        <span>근무를 등록하기 전에는 상생지원단 전원에게 알림을 보내요.</span>
      ) : (
        <>
          <strong>지금 상생지원단 {current?.user_name ?? "없음"}</strong>
          {current && <span>{clock(current.ends_at)}까지</span>}
          {current?.backup_user_name && (
            <span>예비 {current.backup_user_name}</span>
          )}
          {next && (
            <span>
              다음{" "}
              {day(next.starts_at) === day(now)
                ? clock(next.starts_at)
                : nextLabel(next.starts_at)}{" "}
              {next.user_name}
            </span>
          )}
        </>
      )}
      {gaps.map((gap) =>
        link ? (
          <a className="gap-label" key={gap.starts_at} href={href}>
            {gapLabel(gap, now)}
          </a>
        ) : (
          <strong className="gap-label" key={gap.starts_at}>
            {gapLabel(gap, now)}
          </strong>
        ),
      )}
      {link && !gaps.length && <a href={href}>근무표 보기</a>}
    </div>
  );
}

export function MyDuty({ me }: { me: S["Me"] }) {
  const { data } = useDuty(me);
  const items = data?.items.filter((a) => a.roster_used) ?? [];
  if (!data || !items.length) return null;
  // 구역이 둘 이상이어도 띠는 한 줄(좁은 화면에서만 줄바꿈).
  return (
    <div className="duty-strips">
      {items.map((info) => (
        <Assignment
          key={info.area_id}
          info={info}
          me={me}
          now={data.server_time}
        />
      ))}
    </div>
  );
}

function Assignment({
  info,
  me,
  now,
}: {
  info: S["DutyNowArea"];
  me: S["Me"];
  now: string;
}) {
  const { area_name, area_id, me_on_duty, current, next } = info;
  const mine = (shift: S["RosterShift"]) =>
    shift.user_id === me.user_id || shift.backup_user_id === me.user_id;
  const active = me_on_duty !== "none" && current;
  // The area's next shift need not be mine. Look ahead only when necessary.
  const today = day(now);
  const query = { area_id, from: at(today), to: at(plus(today, 8)) };
  const roster = useQuery({
    queryKey: ["my-duty", me.user_id, query, next?.id],
    enabled: !active && !!next && !mine(next),
    queryFn: () =>
      result(api.GET("/api/v1/duty/roster", { params: { query } })),
    refetchInterval: interval(me.poll.signal_ms),
  });
  const upcoming =
    next && mine(next)
      ? next
      : roster.data?.items.find(
          (s) => mine(s) && Date.parse(s.starts_at) > Date.parse(now),
        );
  return (
    <a
      className="duty-strip"
      href={`/ops/duty?area=${area_id}`}
      aria-live="polite"
    >
      {active ? (
        <>
          <strong>
            지금 {area_name}{" "}
            {me_on_duty === "backup" ? "예비 상생지원단원이에요" : "상생지원단이에요"}
          </strong>
          <span>{clock(active.ends_at)}까지</span>
        </>
      ) : (
        <>
          <strong>{area_name}</strong>
          <span>
            내 근무 아님
            {current ? ` · 지금 상생지원단 ${current.user_name}` : ""}
          </span>
          {upcoming && <span>다음 근무 {nextLabel(upcoming.starts_at)}</span>}
        </>
      )}
    </a>
  );
}
