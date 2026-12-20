"use client";
import { useView, updateView } from "@/lib/view";
import { useState, useEffect } from "react";
import { Alerts } from "@/components/alerts";
import { MyDuty } from "@/components/duty";
import { useQuery } from "@tanstack/react-query";
import { api, csrf, result } from "@/lib/api/client";
import { type S, tab } from "@/lib/labels";
import { interval, receivedAt } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { Staff, ReportCard, FirstReport, useReports } from "@/components/staff";
import { List } from "@/components/list";
import { Detail, Handle } from "@/components/detail";
import {
  Badge,
  Card,
  Button,
  WriteButton,
  Wait,
  Tabs,
  ErrorState,
  EmptyState,
  GuestMessage,
} from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["merchant", "duty"]}>
      {(me) => <Inbox key={me.user_id} me={me} />}
    </Staff>
  );
}

// "22:00 야외석 22시 정리"처럼 같은 시각이 두 번 나오지 않게: 글 속 "22시"는 빼고 "(22:00)"만 남긴다.
function actionLabel(text: string, due: string) {
  const h = Number(due.slice(0, 2));
  const plain = text.replace(new RegExp(`\\s*${h}시\\s*`), " ").trim();
  return `${plain} (${due})`;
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
    if (me.read_only) return;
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
        <h2>맡은 가게 예방 조치</h2>
        {/* 둘러보기는 목록이 비면 서버가 이미 노랑 가정 목록을 준다. 그때는 눌러도 같으니 단추를 두지 않는다. */}
        {me.demo_mode && !(q.data?.assumed && !preview) && (
          <Button aria-pressed={preview} onClick={() => show(!preview)}>
            {preview ? "미리 보기 끄기" : "노랑 신호일 때 미리 보기"}
          </Button>
        )}
      </div>
      {q.data?.assumed && (
        <small className="tab-note">
          노랑 신호가 뜬다고 가정했을 때의 예시예요. 오늘 실제 조치가 아닙니다.
        </small>
      )}
      {!q.data ? (
        <Wait q={q} />
      ) : !q.data.items.length ? (
        <small>예정된 예방 조치가 없습니다</small>
      ) : (
        q.data.items.map((a, i) => (
          <div className="row" key={i}>
            {a.assumed && <Badge>가정값</Badge>}
            {actionLabel(a.text, a.due_time)}
            <WriteButton
              disabled={!a.id || a.assumed || !!a.done_at}
              busy={busy}
              onClick={() => done(a.id!)}
            >
              확인했어요
            </WriteButton>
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
        {active.some((r) => r.is_synthetic) && <small>가상 민원 포함</small>}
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
            지난 민원 {formatNumber(past.length)}건
            {past.some((r) => r.is_synthetic) && <small>가상 민원 포함</small>}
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
  const latest = q.data?.items[0];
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
          <h1>상생지원단 · 민원 처리</h1>
          {shop && me.store_name && me.store_name !== me.display_name && (
            <small>{me.store_name}</small>
          )}
        </div>
        <Alerts me={me} select={select} />
      </div>
      {!shop && <MyDuty me={me} />}
      {/* 둘러보기: 폰 띠에는 안내 글이 안 보여서, 점선 버튼이 왜 안 눌리는지 여기서 알린다. */}
      <small>
        {me.read_only ? <GuestMessage /> : "화면을 켜 두면 새 민원 알림을 받을 수 있습니다."}
      </small>
      <span className="sr-only" aria-live="polite">
        {latest &&
          (me.read_only
            ? `최근 민원 ${receivedAt(latest.created_at, me.server_time)} 접수`
            : `최근 민원 ${latest.public_code}`)}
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
          {/* 탭을 바꾸는 동안(placeholder)에는 이전 탭 목록 길이와 새 탭 건수를 비교하지 않는다. */}
          {!shop && counts && q.data && !q.isPlaceholderData && counts[filter] > q.data.items.length && (
            <small>
              전체 {formatNumber(counts[filter])}건 중 최근{" "}
              {formatNumber(q.data.items.length)}건만 보여 드려요.
            </small>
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
              <EmptyState>목록에서 민원을 선택하세요</EmptyState>
            )}
          </Card>
        )}
      </div>
    </main>
  );
}
