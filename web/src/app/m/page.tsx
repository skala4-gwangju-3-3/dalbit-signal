"use client";
import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, csrf, result } from "@/lib/api/client";
import { type S, tab, notice } from "@/lib/labels";
import { interval, clock } from "@/lib/time";
import { Staff, Labels, useReports } from "@/components/staff";
import { List } from "@/components/list";
import { Detail, Handle } from "@/components/detail";
import {
  Badge,
  Card,
  Button,
  Wait,
  Tabs,
  Countdown,
  ErrorState,
  EmptyState,
} from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["merchant", "duty"]}>{(me) => <Inbox me={me} />}</Staff>
  );
}
function Alerts({ me, select }: { me: S["Me"]; select: (id: string) => void }) {
  const q = useQuery({
    queryKey: ["alerts"],
    queryFn: () => result(api.GET("/api/v1/notifications")),
    refetchInterval: interval(me.poll.staff_ms),
  });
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
      (q.data.unread ? `(${q.data.unread}) ` : "") + "달빛신호등";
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
  if (!q.data) return <Wait q={q} />;
  return (
    <details>
      <summary aria-live="polite">알림 {q.data.unread}건</summary>
      {q.data.items.map((n) => (
        <Button
          key={n.id}
          onClick={async () => {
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
          {clock(n.created_at)} · {notice[n.kind]} {n.public_code}
        </Button>
      ))}
      {error != null && <ErrorState error={error} />}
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
    <Card>
      <h2>오늘 할 일</h2>
      {me.demo_mode && (
        <Button aria-pressed={preview} onClick={() => show(!preview)}>
          {preview ? "가정 끄기" : "가정 신호로 미리 보기"}
        </Button>
      )}
      {!q.data ? (
        <Wait q={q} />
      ) : !q.data.items.length ? (
        <small>오늘은 할 일이 없습니다</small>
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
function Inbox({ me }: { me: S["Me"] }) {
  const shop = me.role === "merchant";
  const [filter, change] = useState<S["ReportTab"]>("open");
  const [id, select] = useState("");
  const q = useReports(me, { tab: shop ? "all" : filter });
  const counts = q.data?.counts;
  const items = {
    review: tab.review,
    open: tab.open,
    awaiting_reply: tab.awaiting_reply,
    done: tab.done,
  };
  return (
    <main className="wrap stack">
      <div className="row between">
        <h1>{shop ? me.store_name || "내 가게" : "당번"} · 신고 처리</h1>
        <Alerts me={me} select={select} />
      </div>
      <p>이 화면을 켜 두세요. 화면이 꺼지면 알림이 오지 않습니다.</p>
      <span className="sr-only" aria-live="polite">
        {q.data?.items.length ? `최근 신고 ${q.data.items[0].public_code}` : ""}
      </span>
      <div className={"inbox " + (id ? "selected" : "")}>
        <div className="stack">
          {shop ? (
            me.features.actions && <Actions me={me} />
          ) : (
            <Tabs
              value={filter}
              onSelect={(k) => {
                change(k as S["ReportTab"]);
                select("");
              }}
              items={Object.fromEntries(
                Object.entries(items).map(([k, v]) => [
                  k,
                  v + " " + (counts?.[k as keyof typeof items] ?? 0),
                ]),
              )}
            />
          )}
          {(!q.data || q.error) && <Wait q={q} />}
          {q.data && (
            <List
              items={q.data.items}
              render={(r) => (
                <>
                  <Button
                    className="record"
                    aria-pressed={r.id === id}
                    onClick={() => select(r.id)}
                  >
                    <Labels r={r} />
                    <strong>
                      {r.is_flagged && shop
                        ? "당번이 확인 중입니다"
                        : r.summary_ko || "내용 확인 중"}
                    </strong>
                    <span className="row between">
                      <small>
                        {r.public_code} ·{" "}
                        {Math.max(
                          0,
                          Math.floor(
                            (Date.parse(q.data.server_time) -
                              Date.parse(r.created_at)) /
                              60000,
                          ),
                        )}
                        분 전
                      </small>
                      <small>
                        열람 <Countdown deadline={r.deadlines.ack} />
                      </small>
                    </span>
                  </Button>
                  {shop && <Handle row={r} />}
                </>
              )}
            />
          )}
        </div>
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
      </div>
    </main>
  );
}
