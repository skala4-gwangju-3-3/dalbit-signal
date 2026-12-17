"use client";
import { useView, updateView } from "@/lib/view";
import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, csrf, result } from "@/lib/api/client";
import { type S, tab, notice } from "@/lib/labels";
import { interval, receivedAt } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { Staff, ReportCard, FirstReport, useReports } from "@/components/staff";
import { List } from "@/components/list";
import { Detail, Handle } from "@/components/detail";
import {
  Badge,
  Card,
  Button,
  Wait,
  Tabs,
  ErrorState,
  EmptyState,
} from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["merchant", "duty"]}>
      {(me) => <Inbox key={me.user_id} me={me} />}
    </Staff>
  );
}
function Alerts({ me, select }: { me: S["Me"]; select: (id: string) => void }) {
  const q = useQuery({
    queryKey: ["alerts"],
    queryFn: () => result(api.GET("/api/v1/notifications")),
    refetchInterval: interval(me.poll.staff_ms),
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
    document.title =
      (q.data.unread ? `(${formatNumber(q.data.unread)}) ` : "") + "달빛신호등";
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
  if (!q.data)
    return q.error ? (
      <Button className="alert-retry" onClick={() => q.refetch()}>
        알림 재시도
      </Button>
    ) : (
      <small className="health weekly">알림 확인 중</small>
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
      <summary className="btn" aria-live="polite">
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
        {!q.data.items.length && <small>새 알림이 없습니다</small>}
        {q.data.items.map((n) => (
          <Button
            key={n.id}
            data-read={!!n.read_at}
            onClick={async () => {
              if (panel.current) {
                panel.current.open = false;
                panel.current.querySelector("summary")?.focus();
              }
              if (n.report_id) select(n.report_id);
              try {
                await result(
                  api.POST("/api/v1/notifications/{nid}/read", {
                    params: { path: { nid: n.id }, header: csrf },
                  }),
                );
                await q.refetch();
              } catch (e) {
                fail(e);
              }
            }}
          >
            <time dateTime={n.created_at}>{receivedAt(n.created_at, me.server_time)}</time>
            <span>{notice[n.kind]}</span>
            <small>{n.public_code}</small>
          </Button>
        ))}
        {error != null && <ErrorState error={error} />}
      </div>
    </details>
  );
}
function Actions({ me }: { me: S["Me"] }) {
  const [preview, show] = useState(false);
  const [error, fail] = useState<unknown>();
  const [busy, set] = useState(false);
  const q = useQuery({
    queryKey: ["actions", preview],
    queryFn: () =>
      result(api.GET("/api/v1/actions", { params: { query: { preview } } })),
    refetchInterval: interval(me.poll.signal_ms),
  });
  async function done(aid: string) {
    set(true);
    try {
      await result(
        api.POST("/api/v1/actions/{aid}/done", {
          params: { path: { aid }, header: csrf },
        }),
      );
      await q.refetch();
    } catch (e) {
      fail(e);
    } finally {
      set(false);
    }
  }
  return (
    <Card className="prevention">
      <div className="row between">
        <h2>예방 조치</h2>
        {me.demo_mode && (
          <Button aria-pressed={preview} onClick={() => show(!preview)}>
            {preview ? "미리 보기 끄기" : "노랑 신호일 때 미리 보기"}
          </Button>
        )}
      </div>
      {!q.data ? (
        <Wait q={q} />
      ) : !q.data.items.length ? (
        <small>예정된 예방 조치가 없습니다</small>
      ) : (
        q.data.items.map((a, i) => (
          <div className="row" key={i}>
            {a.assumed && <Badge tone="yellow">가정값</Badge>}
            {a.due_time} {a.text}
            <Button
              disabled={!a.id || a.assumed || !!a.done_at}
              busy={busy}
              onClick={() => done(a.id!)}
            >
              했어요
            </Button>
          </div>
        ))
      )}
      {error != null && <ErrorState error={error} />}
    </Card>
  );
}
function ShopQueue({
  data,
  id,
  select,
  me,
}: {
  data: S["ReportList"];
  id: string;
  select: (id: string) => void;
  me: S["Me"];
}) {
  // Keep just-finished cards reachable for the server's undo window.
  const [recent, keep] = useState<Record<string, number>>({});
  useEffect(() => {
    const next = Math.min(...Object.values(recent));
    if (!Number.isFinite(next)) return;
    const timer = setTimeout(
      () => {
        const now = Date.now();
        keep((prev) =>
          Object.fromEntries(
            Object.entries(prev).filter(([, until]) => until > now),
          ),
        );
      },
      Math.max(0, next - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [recent]);
  const queued = (r: S["ReportCore"]) =>
    ["received", "assigned", "acked"].includes(r.status) ||
    (r.status === "resolved" && !!recent[r.id]);
  const active = data.items.filter(queued);
  const past = data.items.filter((r) => !queued(r));
  const card = (r: S["ReportCore"]) => (
    <ReportCard
      r={r}
      selected={r.id === id}
      select={select}
      now={data.server_time}
      merchant
    />
  );
  return (
    <>
      <div className="row between">
        <h2>오늘 할 일</h2>
        {active.some((r) => r.is_synthetic) && <small>가상 신고 포함</small>}
      </div>
      {active.length ? (
        <List
          items={active}
          render={(r) => (
            <>
              {card(r)}
              <Handle
                row={r}
                onResolved={(until) => {
                  if (until)
                    keep((prev) => ({ ...prev, [r.id]: Date.parse(until) }));
                }}
              />
            </>
          )}
        />
      ) : (
        <EmptyState>지금 할 일이 없습니다</EmptyState>
      )}
      {me.features.actions && <Actions me={me} />}
      {past.length > 0 && (
        <details className="history">
          <summary>
            지난 신고 {formatNumber(past.length)}건
            {past.some((r) => r.is_synthetic) && <small>가상 신고 포함</small>}
          </summary>
          <List items={past} render={card} />
        </details>
      )}
    </>
  );
}
function Inbox({ me }: { me: S["Me"] }) {
  const shop = me.role === "merchant";
  const { query, id, inspect: select } = useView(me);
  const choice = (["awaiting_reply", "review", "open", "done"] as const).find(
    (k) => k === query.get("tab"),
  );
  const [initial, choose] = useState<S["ReportTab"]>();
  const filter = choice ?? initial ?? "awaiting_reply";
  const q = useReports(me, { tab: shop ? "all" : filter });
  const counts = q.data?.counts;
  // Choose once. Never move the operator away from a tab as its count changes.
  if (!shop && !initial && !choice && counts)
    choose(counts.awaiting_reply ? "awaiting_reply" : "open");
  const items = {
    awaiting_reply: tab.awaiting_reply,
    open: tab.open,
    review: tab.review,
    done: tab.done,
  };
  return (
    <main className={shop ? "wrap stack tasks merchant" : "wrap stack tasks"}>
      <div className="row between">
        <div>
          <h1>{shop ? "가게" : "당번"} · 신고 처리</h1>
          {shop && me.store_name && me.store_name !== me.display_name && (
            <small>{me.store_name}</small>
          )}
        </div>
        <Alerts me={me} select={select} />
      </div>
      <small>화면을 켜 두면 새 신고 알림을 받을 수 있습니다.</small>
      <span className="sr-only" aria-live="polite">
        {q.data?.items.length ? `최근 신고 ${q.data.items[0].public_code}` : ""}
      </span>
      <div className={"inbox " + (id ? "selected" : "")}>
        <div className="stack" aria-busy={q.isPlaceholderData}>
          {!shop && counts && (
            <Tabs
              value={filter}
              onSelect={(k) => {
                updateView({ tab: k, report: undefined });
              }}
              items={Object.fromEntries(
                Object.entries(items).map(([k, v]) => [
                  k,
                  v + " " + formatNumber(counts[k as keyof typeof items]),
                ]),
              )}
            />
          )}
          {(!q.data || q.error) && <Wait q={q} />}
          {q.data &&
            (shop ? (
              <ShopQueue data={q.data} id={id} select={select} me={me} />
            ) : counts?.all === 0 ? (
              <FirstReport />
            ) : (
              <List
                items={q.data.items}
                render={(r) => (
                  <ReportCard
                    r={r}
                    selected={r.id === id}
                    select={select}
                    now={q.data.server_time}
                  />
                )}
              />
            ))}
        </div>
        {(id || (q.data && !q.error && (shop || counts?.all !== 0))) && (
          <Card className="details">
            {id ? (
              <>
                <Button onClick={() => select("")}>목록으로</Button>
                <Detail key={id} id={id} me={me} />
              </>
            ) : (
              <EmptyState>목록에서 신고를 선택하세요</EmptyState>
            )}
          </Card>
        )}
      </div>
    </main>
  );
}
