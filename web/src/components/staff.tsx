"use client";
import { clearReplyDrafts, keepReplyDraftsOf } from "@/lib/reply-draft";
import { Select } from "./ui/select";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { createContext, type CSSProperties, type ReactNode, useContext, useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import dynamic from "next/dynamic";
import Guide from "./guide";
import { staffGuide } from "./guide-text";
import { useNavHint } from "./nav-hint";
import { forgetNav, rememberNav } from "@/lib/nav-hint";
import { toast } from "@/lib/toast";
import { Toasts } from "./toasts";
import { api, csrf, result, Problem } from "@/lib/api/client";
import { type S, category, status, urgency } from "@/lib/labels";
import { areaGroups, areas, shortZone } from "@/lib/ops-labels";
import { interval, receivedAt } from "@/lib/time";
import { loadReports, nextStep, type ReportFilter } from "@/lib/reports";
import { Badge, Brand, Button, Wait, EmptyState, ErrorState, GuestSession, WriteButton } from "./ui";
import { Countdown } from "./ui/data-parts";
import { GuestBar } from "./ui/guest-bar";
const Push = dynamic(() => import("./push"), { ssr: false });
export const PushNotice = createContext("");

export function FirstReport({ area, scope }: { area?: string; scope?: string }) {
  if (scope?.startsWith("yj-")) {
    return (
      <div className="queue-empty first-report yajang-empty">
        <EmptyState>아직 들어온 민원이 없어요</EmptyState>
        <small>
          <span className="unit">달빛야장 1기는 QR 안내판을 붙이기 전이라</span>{" "}
          <span className="unit">실제 민원이 아직 없어요.</span>{" "}
          <span className="unit">신호·구역·가게 목록은 준비돼 있어요.</span>
        </small>
        <a className="btn" href="/ops?area=seongsu-cafe">
          가상 민원으로 처리 흐름 보기 → 성수카페거리
        </a>
        {area && (
          <a className="btn" href={`/ops/print/qr?area=${encodeURIComponent(area)}`}>
            QR 인쇄
          </a>
        )}
      </div>
    );
  }
  return (
    <div className="queue-empty first-report">
      <EmptyState>아직 들어온 민원이 없습니다</EmptyState>
      <small>QR 안내판을 붙이면 여기에 민원이 쌓입니다</small>
      {area && (
        <a className="btn" href={`/ops/print/qr?area=${encodeURIComponent(area)}`}>
          QR 인쇄
        </a>
      )}
    </div>
  );
}
export function Staff({
  allow,
  children,
  guestPreview,
}: {
  allow: S["Role"][];
  children: (me: S["Me"]) => ReactNode;
  guestPreview?: ReactNode;
}) {
  const q = useQuery({
    queryKey: ["me"],
    queryFn: () => result(api.GET("/api/v1/me")),
  });
  const me = q.data;
  const path = usePathname();
  const [busy, set] = useState(false);
  const [changing, setChanging] = useState(false);
  const [pushNotice, setPushNotice] = useState("");
  const guest = me?.read_only === true;
  // 세션이 오기 전에는 직전 접속의 표시 힌트로 같은 메뉴 자리를 그린다. 권한 판단은 me(서버)만 쓴다.
  const hint = useNavHint();
  const view = me ? { role: me.role, guest } : hint;
  const navGuest = view?.guest === true;
  const [pushSeen, setPushSeen] = useState<boolean | null>(null);
  // 이 탭에 남은 회신 초안은 지금 로그인한 직원 것만 둔다(다른 계정·둘러보기 세션으로 바뀌면 지운다).
  const meId = me?.user_id;
  useEffect(() => {
    if (meId) keepReplyDraftsOf(guest ? undefined : meId);
  }, [meId, guest]);
  const unauthorized = q.error instanceof Problem && q.error.status === 401;
  useEffect(() => {
    if (unauthorized) forgetNav();
  }, [unauthorized]);
  const role = me?.role;
  useEffect(() => {
    if (!role) return;
    if (guest) {
      rememberNav({ role, guest: true, pw: 0, ph: 0, aw: 0, pk: 0 });
      return;
    }
    if (pushSeen === null) return;
    const head = document.querySelector("header.nav");
    const account = head?.querySelector<HTMLElement>(".account");
    if (!head || !account) return;
    const push = head.querySelector<HTMLElement>(".push-control");
    const measure = () => {
      let pw = 0;
      let ph = 0;
      let pk: 0 | 1 | 2 = 0;
      if (push) {
        const r = push.getBoundingClientRect();
        pw = r.width;
        ph = r.height;
        pk = push.hasAttribute("data-denied") ? 2 : push.querySelector("span") ? 1 : 0;
      }
      // 계정 칸이 줄 전체로 늘어나는 폭에서도 내용 폭만 기억한다.
      const kids = [...account.children].map((c) => c.getBoundingClientRect());
      const aw = kids.length
        ? Math.max(...kids.map((k) => k.right)) - Math.min(...kids.map((k) => k.left))
        : 0;
      rememberNav({ role, guest: false, pw, ph, aw, pk });
    };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(account);
    if (push) watch.observe(push);
    return () => watch.disconnect();
  }, [role, guest, pushSeen]);
  async function logout(to: "/" | "/login") {
    if (!me || changing || busy) return;
    set(true);
    if (!guest) {
      try {
        const { disable } = await import("@/lib/push");
        await disable({ user: me.user_id }, true);
      } catch {
        // A failed device cleanup must never prevent sign-out.
        toast("알림 해제를 확인하지 못했어요. 기기 설정에서 알림을 확인해 주세요.");
      }
    }
    try {
      await result(
        api.POST("/api/v1/auth/logout", { params: { header: csrf } }),
      );
      forgetNav();
      clearReplyDrafts();
      location.replace(to);
    } catch {
      toast("로그아웃하지 못했습니다. 다시 시도해 주세요.");
      set(false);
    }
  }
  return (
    <GuestSession.Provider value={guest ? { busy, logout } : null}>
      {guest && me && <Guide text={staffGuide(path, me.role)} />}
      <Toasts />
      <GuestBar />
      <Brand>
        <nav aria-label="직원 메뉴" aria-busy={me ? undefined : true}>
          {view && (
            <>
              {["merchant", "duty"].includes(view.role) && (
                <a href="/m" aria-current={path === "/m" ? "page" : undefined}>
                  민원 처리
                </a>
              )}
              {view.role !== "merchant" && (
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
                민원 위험도
              </a>
              {view.role !== "merchant" && (
                <a href="/ops/duty" aria-current={path === "/ops/duty" ? "page" : undefined}>
                  근무표
                </a>
              )}
              {view.role === "ops" && (
                <>
                  <a
                    href="/ops/system"
                    aria-current={path === "/ops/system" ? "page" : undefined}
                  >
                    시스템
                  </a>
                  {!navGuest && (
                    <a
                      href="/ops/print/qr"
                      aria-current={path === "/ops/print/qr" ? "page" : undefined}
                    >
                      QR 인쇄
                    </a>
                  )}
                </>
              )}
            </>
          )}
        </nav>
        <div className="nav-end">
        {me && (guest ? (
          <div hidden>
            <WriteButton>알림 켜기</WriteButton>
            <WriteButton>시험 알림</WriteButton>
          </div>
        ) : (
          <Push
            target={{ user: me.user_id }}
            locked={busy}
            onBusy={setChanging}
            onNotice={setPushNotice}
            onSettle={setPushSeen}
          />
        ))}
        {!navGuest && pushSeen === null && hint && hint.pw > 0 && (
          // 알림 영역이 늦게 와도 메뉴가 밀리지 않게, 같은 규칙을 타는 빈 자리를 직전 크기로 먼저 둔다.
          <div
            className="push-control push-hold"
            aria-hidden="true"
            data-denied={hint.pk === 2 ? "" : undefined}
            style={{ "--pw": `${hint.pw}px`, minHeight: hint.ph } as CSSProperties}
          >
            {hint.pk > 0 && <span />}
          </div>
        )}
        {view && !navGuest && (
          <div
            className="account"
            style={!me && !navGuest && hint?.aw ? { minWidth: hint.aw } : undefined}
          >
            <span className="user">{me?.display_name}</span>
            <Button onClick={() => logout("/login")} busy={busy} disabled={!me || changing}>
              로그아웃
            </Button>
          </div>
        )}
        </div>
      </Brand>
      {!me ? (
        <main className="wrap">
          <Wait q={q} />
        </main>
      ) : guest && guestPreview ? (
        guestPreview
      ) : !allow.includes(me.role) ? (
        <main className="wrap">
          {guest && path === "/ops/system" ? (
            <p>시스템 상태는 운영 역할로 볼 수 있어요.</p>
          ) : (
            <ErrorState error={new Problem(403)} />
          )}
        </main>
      ) : (
        <PushNotice.Provider value={guest ? "" : pushNotice}>{children(me)}</PushNotice.Provider>
      )}
    </GuestSession.Provider>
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
      {...areaGroups(me.area_ids)}
      value={value}
      onChange={change}
    />
  );
}
export function Labels({
  r,
  children,
}: {
  r: S["ReportCore"];
  children?: ReactNode;
}) {
  return (
    <span className="row tags">
      <Badge tone="navy">{category[r.category]}</Badge>
      <Badge tone={r.urgency === "urgent" ? "red" : ""}>
        {urgency[r.urgency]}
      </Badge>
      <Badge
        tone={
          r.status === "escalated"
            ? "red"
            : r.status === "replied"
              ? "green"
              : ""
        }
      >
        {status[r.status]}
      </Badge>
      {children}
    </span>
  );
}
export function ReportLocation({ r }: { r: S["ReportCore"] }) {
  const guest = useContext(GuestSession);
  return (
    <small className="report-location">
      <span title={r.zone_name}>{shortZone(r.zone_name)}</span>{" "}
      {!guest && <span className="code">{r.public_code}</span>}
    </small>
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
  now: string;
  merchant?: boolean;
  demo?: boolean;
}) {
  const step = nextStep(r.status);
  return (
    <Button
      className="record"
      aria-pressed={selected}
      onClick={() => select(r.id)}
      data-synthetic={r.is_synthetic || undefined}
      data-demo={(demo && r.is_demo_case) || undefined}
    >
      <Labels r={r} />
      <ReportLocation r={r} />
      <strong>
        {merchant && r.is_flagged
          ? "상생지원단이 확인 중입니다"
          : r.summary_ko?.trim().split("\n")[0] ||
            `${r.zone_name} ${category[r.category]} 민원`}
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
          {receivedAt(r.created_at, now)} 접수
        </small>
        {step && r.deadlines[step].state !== "done" && (
          <span>
            {{ ack: "열람", action: "조치", reply: "회신" }[step]} 기한{" "}
            <Countdown deadline={r.deadlines[step]} />
          </span>
        )}
      </span>
    </Button>
  );
}
export function useReports(
  me: S["Me"],
  filter: ReportFilter,
  ops = false,
  enabled = true,
) {
  const client = useQueryClient();
  const queryKey = ["reports", me.user_id, filter];
  return useQuery({
    queryKey,
    enabled,
    placeholderData: ops ? undefined : keepPreviousData,
    queryFn: ({ signal }) => {
      const prev = client.getQueryData<S["ReportList"]>(queryKey);
      return loadReports(prev, filter, (query) =>
        result(
          api.GET("/api/v1/reports", {
            signal,
            params: { query },
            querySerializer: { array: { style: "form", explode: false } },
          }),
        ),
      );
    },
    refetchInterval: (q) =>
      interval(
        q.state.data?.poll_after_ms,
        ops ? me.poll.ops_ms : me.poll.staff_ms,
      ),
  });
}
