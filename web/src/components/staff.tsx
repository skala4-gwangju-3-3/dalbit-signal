"use client";
import { Select } from "./ui/select";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { usePathname } from "next/navigation";
import { Toaster, toast } from "sonner";
import { api, csrf, result, Problem } from "@/lib/api/client";
import { type S, category, role, status, urgency, areas } from "@/lib/labels";
import { clock, duration, interval } from "@/lib/time";
import { Badge, Brand, Button, Countdown, Wait, ErrorState } from "./ui";
export function Staff({
  allow,
  children,
}: {
  allow: S["Role"][];
  children: (me: S["Me"]) => ReactNode;
}) {
  const q = useQuery({
    queryKey: ["me"],
    queryFn: () => result(api.GET("/api/v1/me")),
  });
  const me = q.data;
  const path = usePathname();
  const [busy, set] = useState(false);
  async function logout() {
    set(true);
    try {
      await result(
        api.POST("/api/v1/auth/logout", { params: { header: csrf } }),
      );
      location.replace("/login");
    } catch {
      toast("로그아웃하지 못했습니다. 다시 시도해 주세요.");
      set(false);
    }
  }
  return (
    <>
      <Toaster position="top-center" />
      <Brand>
        {me && (
          <>
            <nav aria-label="직원 메뉴">
              {["merchant", "duty"].includes(me.role) && (
                <a href="/m" aria-current={path === "/m" ? "page" : undefined}>
                  신고 처리
                </a>
              )}
              {me.role !== "merchant" && (
                <a
                  href="/ops"
                  aria-current={path === "/ops" ? "page" : undefined}
                >
                  운영 현황
                </a>
              )}
              <a
                href="/ops/signal"
                aria-current={path === "/ops/signal" ? "page" : undefined}
              >
                오늘 밤 신호
              </a>
              {me.role === "ops" && (
                <>
                  <a
                    href="/ops/system"
                    aria-current={path === "/ops/system" ? "page" : undefined}
                  >
                    시스템
                  </a>
                  <a
                    href="/ops/print/qr"
                    aria-current={path === "/ops/print/qr" ? "page" : undefined}
                  >
                    QR 인쇄
                  </a>
                </>
              )}
            </nav>
            <div className="account">
              <span className="user">
                {role[me.role]} · {me.display_name}
              </span>
              <Button onClick={logout} busy={busy}>
                로그아웃
              </Button>
            </div>
          </>
        )}
      </Brand>
      {!me ? (
        <main className="wrap">
          <Wait q={q} />
        </main>
      ) : !allow.includes(me.role) ? (
        <main className="wrap">
          <ErrorState error={new Problem(403)} />
        </main>
      ) : (
        children(me)
      )}
    </>
  );
}
export function AreaSelect({
  me,
  value,
  change,
}: {
  me: S["Me"];
  value: S["AreaId"];
  change: (a: S["AreaId"]) => void;
}) {
  return (
    <Select
      label="상권"
      options={me.area_ids}
      labels={areas}
      value={value}
      onChange={change}
    />
  );
}
export function Labels({ r }: { r: S["ReportCore"] }) {
  return (
    <span className="row tags">
      <Badge tone="navy">{category[r.category]}</Badge>
      <Badge tone={r.urgency === "urgent" ? "red" : ""}>
        {urgency[r.urgency]}
      </Badge>
      <Badge tone={r.status === "escalated" ? "red" : "green"}>
        {status[r.status]}
      </Badge>
    </span>
  );
}
export function ReportCard({
  r,
  select,
  selected,
  now,
  merchant,
  demo,
}: {
  r: S["ReportCore"];
  select: (id: string) => void;
  selected?: boolean;
  now?: string;
  merchant?: boolean;
  demo?: boolean;
}) {
  const step =
    r.status === "acked"
      ? "action"
      : r.status === "resolved"
        ? "reply"
        : ["received", "assigned"].includes(r.status)
          ? "ack"
          : null;
  const elapsed =
    now &&
    Math.max(
      0,
      Math.floor((Date.parse(now) - Date.parse(r.created_at)) / 60000),
    );
  return (
    <Button
      className="record"
      aria-pressed={selected}
      onClick={() => select(r.id)}
      data-synthetic={r.is_synthetic || undefined}
      data-demo={(demo && r.is_demo_case) || undefined}
    >
      <span className="row between">
        <Labels r={r} />
        <small>{r.zone_name}</small>
      </span>
      <strong>
        {merchant && r.is_flagged
          ? "당번이 확인 중입니다"
          : r.summary_ko?.trim().split("\n")[0] ||
            `${r.zone_name} ${category[r.category]} 신고`}
      </strong>
      <span className="row between meta">
        <small>
          {demo && r.is_demo_case && (
            <svg
              className="demo-clock"
              role="img"
              aria-label="시간 이동 가능"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
            >
              <circle cx="10" cy="10" r="8" />
              <path d="M10 5v5l3 2" />
            </svg>
          )}
          <span className="code">{r.public_code}</span> ·{" "}
          {typeof elapsed === "number"
            ? duration(elapsed) + " 전"
            : clock(r.created_at) + " 접수"}
        </small>
        {step && r.deadlines[step].state !== "done" && (
          <span>
            {{ ack: "열람", action: "조치", reply: "회신" }[step]}{" "}
            <Countdown deadline={r.deadlines[step]} />
          </span>
        )}
      </span>
    </Button>
  );
}
export function merge(
  prev: S["ReportList"] | undefined,
  fresh: S["ReportList"],
) {
  const elapsed = prev
    ? Math.max(
        0,
        Math.round(
          (Date.parse(fresh.server_time) - Date.parse(prev.server_time)) / 1000,
        ),
      )
    : 0;
  const map = new Map(prev?.items.map((x) => [x.id, x]));
  // The delta API omits unchanged rows. Age only those deadlines using the server clock.
  if (elapsed)
    for (const [id, item] of map) {
      const deadlines = { ...item.deadlines };
      for (const key of ["ack", "action", "reply"] as const) {
        const d = deadlines[key];
        if (d.state === "done") continue;
        const remaining_s = d.remaining_s - elapsed;
        const warn =
          (Date.parse(d.due_at) - Date.parse(item.created_at)) / 5000;
        deadlines[key] = {
          ...d,
          remaining_s,
          state:
            remaining_s < 0 ? "overdue" : remaining_s < warn ? "warn" : "ok",
        };
      }
      map.set(id, { ...item, deadlines });
    }
  fresh.items.forEach((x) => map.set(x.id, x));
  fresh.removed_ids.forEach((id) => map.delete(id));
  return {
    ...fresh,
    items: Array.from(map.values()).sort(
      (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
    ),
  };
}
export function useReports(
  me: S["Me"],
  filter: {
    tab?: S["ReportTab"];
    zone?: string;
    status?: S["ReportStatus"][];
    include_synthetic?: boolean;
  },
  ops = false,
) {
  const client = useQueryClient();
  const queryKey = ["reports", me.user_id, filter];
  return useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const prev = client.getQueryData<S["ReportList"]>(queryKey);
      const data = await result(
        api.GET("/api/v1/reports", {
          signal,
          params: {
            query: {
              ...filter,
              tab: prev ? "all" : filter.tab,
              since: prev?.server_time,
              limit: 200,
            },
          },
          querySerializer: { array: { style: "form", explode: false } },
        }),
      );
      const merged = merge(prev, data);
      if (filter.tab && filter.tab !== "all")
        merged.items = merged.items.filter((row) => {
          const open = ["received", "assigned", "acked"].includes(row.status);
          switch (filter.tab) {
            case "review":
              return row.needs_review && (open || row.status === "resolved");
            case "open":
              return open;
            case "awaiting_reply":
              return row.status === "resolved";
            case "done":
              return ["replied", "escalated"].includes(row.status);
          }
        });
      return merged;
    },
    refetchInterval: (q) =>
      interval(
        q.state.data?.poll_after_ms,
        ops ? me.poll.ops_ms : me.poll.staff_ms,
      ),
  });
}
