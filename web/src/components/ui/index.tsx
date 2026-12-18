"use client";
import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
  type ComponentProps,
} from "react";
import { QueryClientContext } from "@tanstack/react-query";
import { guestRoles } from "@/app/guest/roles";
import { useNavHint } from "@/components/nav-hint";
import guestStyles from "@/app/guest/bar.module.css";
import { type S, level, events, step, reason } from "@/lib/labels";
import { clock, receivedAt, duration, remaining } from "@/lib/time";
import { Problem } from "@/lib/api/client";
type Child = { children: ReactNode };
export const GuestSession = createContext<{
  busy: boolean;
  logout: (to: "/" | "/login") => void;
} | null>(null);

export function GuestBar() {
  const guest = useContext(GuestSession);
  const hint = useNavHint();
  // Staff owns the query and re-renders this bar when the session arrives.
  const session = useContext(QueryClientContext)?.getQueryState<S["Me"]>(["me"]);
  useEffect(() => {
    if (guest && location.hash === "#guest-opening")
      history.replaceState(history.state, "", location.pathname + location.search);
  }, [guest]);
  const pending = session?.status === "pending";
  // 세션이 오기 전에도 직전 둘러보기 띠 자리를 먼저 잡아, 헤더가 아래로 밀리지 않게 한다(표시만).
  const role = session?.data?.role ?? (pending && hint?.guest ? hint.role : undefined);
  const bar = guest || (pending && hint?.guest);
  const choice = guestRoles.find((item) => item.role === (role === "merchant" ? "duty" : role));
  return (
    <>
      {bar && (
        <aside className={`guest-bar noPrint ${guestStyles.bar}`} aria-label="둘러보기">
          <strong className={guestStyles.tag}>데모 체험</strong>
          {choice ? (
            <button
              type="button"
              className={guestStyles.role}
              aria-label="역할 바꾸기"
              disabled={guest?.busy}
              onClick={() => guest && window.location.replace("/guest")}
            >
              {choice.name} 화면 <span aria-hidden="true">▾</span>
            </button>
          ) : (
            <span className={guestStyles.role} aria-hidden="true" />
          )}
          {choice && <span className={guestStyles.desc}>{choice.description}</span>}
          <span className={guestStyles.note}>처리·회신은 직원만 할 수 있어요</span>
          <button
            type="button"
            className={guestStyles.home}
            disabled={guest?.busy}
            onClick={() => guest?.logout("/")}
          >
            처음으로
          </button>
        </aside>
      )}
      {pending && (
        <div id="guest-opening" className={`wrap ${guestStyles.opening}`}>
          <p className="skeleton" role="status">
            열고 있어요…
          </p>
        </div>
      )}
    </>
  );
}

export function WriteButton(props: ComponentProps<typeof Button>) {
  return useContext(GuestSession) ? (
    <Button {...props} disabled aria-disabled="true" title="보기 전용" onClick={undefined} />
  ) : (
    <Button {...props} />
  );
}

export function Button({
  busy,
  children,
  ...props
}: ComponentProps<"button"> & { busy?: boolean | string }) {
  return (
    <button type="button" {...props} disabled={!!busy || props.disabled}>
      {busy ? (typeof busy === "string" ? busy : "처리 중") : children}
    </button>
  );
}
export function Banner({ children, tone = "" }: Child & { tone?: string }) {
  return children ? <div className={"banner " + tone}>{children}</div> : null;
}
export function Card({ children, ...props }: ComponentProps<"section">) {
  return (
    <section {...props} className={"card stack " + (props.className || "")}>
      {children}
    </section>
  );
}
export { Brand, Wordmark } from "./brand";
export function Badge({ children, tone = "" }: Child & { tone?: string }) {
  return <span className={"badge " + tone}>{children}</span>;
}
export function Hatch({ children, active }: Child & { active: boolean }) {
  return (
    <div className={active ? "hatch stack" : "stack"}>
      {active && (
        <div>
          <Badge>가정값</Badge>
        </div>
      )}
      {children}
    </div>
  );
}
export function SignalLight({
  value,
  score,
  range,
  small = false,
}: {
  value: S["SignalLevel"];
  score?: number;
  range?: string;
  small?: boolean;
}) {
  return (
    <span className={"light " + value}>
      <span aria-hidden="true">
        {(small ? [value] : ["red", "yellow", "green"]).map((c) => (
          <i key={c} className={c === value ? "lit" : ""} />
        ))}
      </span>
      {level[value]}
      {range && ` ${range}`}
      {score != null && " "}
      {score != null && <strong>{score.toFixed(1)}점</strong>}
    </span>
  );
}
export function EmptyState({ children = "민원이 없습니다" }: Partial<Child>) {
  return <p className="empty">{children}</p>;
}
export function Skeleton() {
  const [show, set] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => set(true), 300);
    return () => clearTimeout(t);
  }, []);
  return show ? (
    <div role="status" className="skeleton">
      <span>불러오는 중…</span>
      <i />
      <i />
      <i />
    </div>
  ) : null;
}
export function GuestMessage() {
  return (
    <>
      둘러보기는 보기만 할 수 있어요.{" "}
      <span className="unit">처리·회신</span> 버튼은 직원 로그인 뒤 쓸 수 있어요.
    </>
  );
}
// Keep the notice inside the current modal's top layer, if one is open.
function GuestNotice() {
  const [visible, show] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => show(false), 4500);
    return () => clearTimeout(timer);
  }, []);
  return visible ? (
    <div role="status" className="guest-notice">
      <GuestMessage />
    </div>
  ) : null;
}
export function ErrorState({
  error,
  retry,
  children,
  id,
}: {
  error: unknown;
  retry?: () => void;
  children?: ReactNode;
  id?: string;
}) {
  const e = error instanceof Problem ? error : null;
  if (useContext(GuestSession) && e?.status === 403) return <GuestNotice />;
  const info = e?.info;
  const msg =
    e?.status === 403
      ? "이 화면을 볼 권한이 없습니다"
      : e?.status === 409
        ? "이미 처리된 민원입니다"
        : e?.status === 429
          ? `잠시 뒤에 다시 보내 주세요(${duration(Math.ceil((info?.retry_after_s ?? 60) / 60))} 뒤)`
          : e?.message || "인터넷 연결을 확인해 주세요";
  return (
    <div role="alert" id={id} className="problem stack">
      <strong>{children ?? msg}</strong>
      {info?.fields?.map(
        (f, i) =>
          !msg.includes(reason[f.reason]) && (
            <span key={i}>{reason[f.reason]}</span>
          ),
      )}
      {retry && <Button onClick={retry}>다시 시도</Button>}
      {info?.request_id && <small>문의 번호 {info.request_id}</small>}
    </div>
  );
}
export function Wait({
  q,
}: {
  q: { error?: unknown; refetch: () => unknown };
}) {
  return q.error ? (
    <ErrorState error={q.error} retry={() => q.refetch()} />
  ) : (
    <Skeleton />
  );
}
export function Field({
  label,
  help,
  error,
  ...props
}: ComponentProps<"input"> & { label: string; help?: string; error?: string }) {
  const id = useId();
  return (
    <label className="field">
      {label}
      <input {...props} aria-invalid={!!error} aria-describedby={id} />
      <small id={id}>{error || help}</small>
    </label>
  );
}
export function TextArea({
  label,
  value,
  maxLength = 500,
  hint,
  issue,
  suffix = "자 남음",
  ...props
}: ComponentProps<"textarea"> & {
  label: string;
  value: string;
  hint?: ReactNode;
  issue?: ReactNode;
  suffix?: string;
}) {
  const id = useId();
  return (
    <div className="field">
      <div className="row between">
        <label htmlFor={id}>{label}</label>
        <small>
          {maxLength - Array.from(value).length}
          {suffix}
        </small>
      </div>
      <textarea
        id={id}
        value={value}
        aria-describedby={id + "help"}
        aria-invalid={!!issue}
        {...props}
      />
      <div id={id + "help"}>
        {hint && <small>{hint}</small>}
        {issue}
      </div>
    </div>
  );
}
type Column = {
  label: string;
  align?: "start" | "center" | "end";
  width?: string;
};
export function Table({
  head,
  rows,
  cards = false,
  total,
}: {
  head: (string | Column)[];
  rows: ReactNode[][];
  cards?: boolean;
  total?: ReactNode[];
}) {
  const columns: Column[] = head.map((h) =>
    typeof h === "string" ? { label: h } : h,
  );
  function align(i: number) {
    return columns[i].align ?? (i === 0 ? "start" : "center");
  }
  const cells = (row: ReactNode[]) =>
    row.map((v, j) => (
      <td key={j} data-align={align(j)} data-label={columns[j].label}>
        {v ?? "—"}
      </td>
    ));
  return rows.length ? (
    <div className={cards ? "table-scroll sources" : "table-scroll"}>
      <table className="data-table">
        <colgroup>
          {columns.map((c) => (
            <col key={c.label} style={{ width: c.width }} />
          ))}
        </colgroup>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={c.label} scope="col" data-align={align(i)}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>{cells(row)}</tr>
          ))}
        </tbody>
        {total && (
          <tfoot>
            <tr>{cells(total)}</tr>
          </tfoot>
        )}
      </table>
    </div>
  ) : (
    <EmptyState>자료 없음</EmptyState>
  );
}
export function Tabs({
  items,
  value,
  onSelect,
}: {
  items: Record<string, string>;
  value: string;
  onSelect: (key: string) => void;
}) {
  return (
    <div className="tabs">
      {Object.entries(items).map(([k, t]) => (
        <Button aria-pressed={k === value} key={k} onClick={() => onSelect(k)}>
          {t}
        </Button>
      ))}
    </div>
  );
}
export function Dialog({
  title,
  children,
  close,
  drawer = false,
}: Child & { title: ReactNode; close: () => void; drawer?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const d = ref.current!;
    const previous = document.activeElement;
    d.showModal();
    return () => {
      d.close();
      if (previous instanceof HTMLElement && previous.isConnected)
        previous.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      className={drawer ? "drawer" : ""}
      ref={ref}
      onCancel={close}
      onClick={(e) => {
        // 바깥(배경) 누르면 닫기. 입력칸이 있는 창은 쓰던 내용이 사라지지 않게 제외.
        const d = e.currentTarget;
        if (e.target !== d || d.querySelector("form,input,textarea,select")) return;
        const r = d.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close();
      }}
      aria-labelledby={id}
    >
      <div className="stack">
        <div className="row between">
          <h2 id={id}>{title}</h2>
          <Button onClick={close}>닫기</Button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Drawer(props: ComponentProps<typeof Dialog>) {
  return <Dialog {...props} drawer />;
}
export function Timeline({
  now,
  items,
  t = (s) => s,
}: {
  t?: (s: string) => string;
  now?: string;
  items: (S["TimelineItem"] | S["ReportEvent"])[];
}) {
  return (
    <ol className="timeline">
      {items.map((e, i) => (
        <li key={i}>
          <time dateTime={e.at}>
            {now ? receivedAt(e.at, now) : clock(e.at)}
          </time>
          {t(events["type" in e ? e.type : e.kind])}
        </li>
      ))}
    </ol>
  );
}
export function StepBar({
  report,
  t = (s) => s,
}: {
  t?: (s: string) => string;
  report: S["PublicReportStatus"];
}) {
  return (
    <ol className="steps">
      {report.steps.map((s) => (
        <li
          key={s.key}
          data-done={!!s.done_at}
          aria-current={report.step === s.key ? "step" : undefined}
        >
          <b>{t(step[s.key])}</b>
          <small>{s.done_at ? clock(s.done_at) : t("대기")}</small>
        </li>
      ))}
    </ol>
  );
}
export function Countdown({ deadline: d }: { deadline: S["Deadline"] }) {
  return (
    <span
      className={
        "countdown " +
        (d.state === "overdue" ? "red" : d.state === "warn" ? "yellow" : "")
      }
    >
      {d.state === "done" ? "완료" : remaining(d.remaining_s)}
    </span>
  );
}
