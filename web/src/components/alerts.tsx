"use client";
import { Fragment, useContext, useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, csrf, result } from "@/lib/api/client";
import { type S, notice } from "@/lib/labels";
import { areas } from "@/lib/ops-labels";
import { interval, receivedAt } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { withUnread } from "@/lib/page-title";
import { Button, ErrorState, WriteButton } from "./ui";
import { PushNotice } from "./staff";
import { toast } from "@/lib/toast";

const urgentKinds = new Set<S["Notification"]["kind"]>([
  "escalated",
  "ack_overdue",
  "action_overdue",
  "reply_due_1h",
  "zone_alert",
]);

export async function markRead(me: Pick<S["Me"], "read_only">, nid: number) {
  if (me.read_only === true) return;
  await result(
    api.POST("/api/v1/notifications/{nid}/read", {
      params: { path: { nid }, header: csrf },
    }),
  );
}

export function Alerts({
  me,
  select,
}: {
  me: S["Me"];
  select: (id: string) => void;
}) {
  const router = useRouter();
  const pushNotice = useContext(PushNotice);
  const q = useQuery({
    queryKey: ["alerts", me.user_id],
    queryFn: () => result(api.GET("/api/v1/notifications")),
    refetchInterval: interval(
      me.role === "ops" || me.role === "gu" ? me.poll.ops_ms : me.poll.staff_ms,
    ),
  });
  const panel = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    function dismiss(event: Event) {
      const el = panel.current;
      if (
        el?.open &&
        event.target instanceof Node &&
        !el.contains(event.target)
      )
        el.open = false;
    }
    document.addEventListener("click", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("click", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, []);
  const audio = useRef<AudioContext | null>(null);
  const last = useRef<number | undefined>(undefined);
  const [error, fail] = useState<unknown>();
  useEffect(() => {
    function arm() {
      if (window.AudioContext) {
        audio.current = new AudioContext();
        void audio.current.resume();
      }
    }
    window.addEventListener("click", arm, { once: true });
    return () => {
      window.removeEventListener("click", arm);
      void audio.current?.close();
    };
  }, []);
  useEffect(() => {
    if (!q.data) return;
    document.title = withUnread(document.title, q.data.unread);
    const newest = Math.max(
      0,
      ...q.data.items.filter((n) => n.kind === "new_report").map((n) => n.id),
    );
    const ctx = audio.current;
    if (last.current !== undefined && newest > last.current && ctx) {
      for (const offset of [0, 0.24]) {
        const tone = ctx.createOscillator();
        const gain = ctx.createGain();
        gain.gain.value = 0.12;
        tone.frequency.value = 440;
        tone.connect(gain).connect(ctx.destination);
        tone.start(ctx.currentTime + offset);
        tone.stop(ctx.currentTime + offset + 0.12);
      }
      navigator.vibrate?.([120, 120, 120]);
    }
    last.current = newest;
  }, [q.data]);
  async function open(n: S["Notification"]) {
    if (panel.current) {
      panel.current.open = false;
      panel.current.querySelector("summary")?.focus();
    }
    fail(null);
    if (n.report_id) select(n.report_id);
    try {
      await markRead(me, n.id);
      if (!n.report_id && me.role !== "merchant") {
        router.push("/ops/duty" + (n.area_id ? `?area=${n.area_id}` : ""));
        return;
      }
      if (!me.read_only) await q.refetch();
    } catch (e) {
      fail(e);
      if (panel.current) panel.current.open = true;
    }
  }
  // 새 알림이 오면 오른쪽 위에 알림창을 띄운다. 처음 불러온 목록은 이미 있던 것이라 띄우지 않는다.
  const seen = useRef<Set<number> | null>(null);
  useEffect(() => {
    if (!q.data) return;
    if (seen.current === null) {
      seen.current = new Set(q.data.items.map((n) => n.id));
      return;
    }
    const fresh = q.data.items
      .filter((n) => !seen.current!.has(n.id))
      .sort((a, b) => a.id - b.id);
    for (const n of fresh) {
      seen.current.add(n.id);
      if (n.read_at) continue;
      const where = n.zone_name || (n.area_id && areas[n.area_id]) || "";
      toast(
        <>
          {notice[n.kind]}
          {n.count != null && ` ${formatNumber(n.count)}건`}
          {where && <small className="toast-where">{where}</small>}
        </>,
        {
          id: `alert-${n.id}`,
          urgent: urgentKinds.has(n.kind),
          onOpen: () => void open(n),
        },
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.data]);
  useEffect(() => {
    const show = () => {
      if (panel.current) panel.current.open = true;
    };
    window.addEventListener("dalbit:open-alerts", show);
    return () => window.removeEventListener("dalbit:open-alerts", show);
  }, []);
  if (!q.data)
    return q.error ? (
      <Button className="alert-retry" onClick={() => q.refetch()}>
        알림 재시도
      </Button>
    ) : (
      <small className="notice-pending">알림 확인 중…</small>
    );
  return (
    <details
      ref={panel}
      className="notifications"
      onKeyDown={(e) => {
        if (e.key === "Escape" && e.currentTarget.open) {
          e.currentTarget.open = false;
          e.currentTarget.querySelector("summary")?.focus();
        }
      }}
    >
      <summary
        className="btn"
        aria-label={`안 읽은 알림 ${formatNumber(q.data.unread)}건`}
      >
        <svg
          aria-hidden="true"
          width="16"
          height="16"
          viewBox="0 0 20 20"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M10 2v1.5M5 9a5 5 0 0 1 10 0c0 3 1 4 2 5.5H3C4 13 5 12 5 9ZM8 17a2.5 2.5 0 0 0 4 0" />
        </svg>
        알림 {formatNumber(q.data.unread)}건
      </summary>
      <div className="notice-panel">
        {pushNotice && <small>{pushNotice}</small>}
        {!q.data.items.length && <small>새 알림이 없습니다</small>}
        {q.data.items.map((n) => (
          <Fragment key={n.id}>
            <Button
              className="record"
              data-read={!!n.read_at}
              aria-description={n.read_at ? "읽음" : "안 읽음"}
              onClick={() => open(n)}
            >
              <span className="meta-parts">
                <span>
                  {notice[n.kind]}
                  {n.count != null && ` ${formatNumber(n.count)}건`}
                </span>
                {n.starts_at && <span>{receivedAt(n.starts_at, q.data!.server_time)}</span>}
              </span>
              <time dateTime={n.created_at}>
                {receivedAt(n.created_at, q.data!.server_time)}
              </time>
              <small className="meta-parts">
                {[
                  n.zone_name || (n.area_id && areas[n.area_id]),
                  me.read_only ? null : n.public_code,
                ]
                  .filter(Boolean)
                  .map((part) => <span key={part}>{part}</span>)}
              </small>
            </Button>
            {me.read_only && !n.read_at && <WriteButton>읽음 처리</WriteButton>}
          </Fragment>
        ))}
        {error != null && <ErrorState error={error} />}
      </div>
    </details>
  );
}
