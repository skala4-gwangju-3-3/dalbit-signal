"use client";
import {
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
  type ComponentProps,
} from "react";
import { reason } from "@/lib/reason";
import { duration } from "@/lib/time";
import { Problem } from "@/lib/api/client";
import { Words } from "./words";
type Child = { children: ReactNode };
export { GuestSession } from "./guest-session";
import { GuestSession } from "./guest-session";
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
export function EmptyState({ children = "민원이 없습니다" }: Partial<Child>) {
  return <p className="empty">{children}</p>;
}
export function Skeleton() {
  const t = useContext(Words);
  const [show, set] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => set(true), 300);
    return () => clearTimeout(t);
  }, []);
  return show ? (
    <div role="status" className="skeleton">
      <span>{t("불러오는 중…")}</span>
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
// 접수 중지 구역에 보낸 409(public_reports.py: CONFLICT_STATE, "지금은 민원을 받지 않는 구역이에요."). 다시 보내도 계속 409다.
export const isClosedZone = (e: unknown) =>
  e instanceof Problem && e.status === 409 && e.info?.code === "CONFLICT_STATE" && /민원을 받지 않/.test(e.info.message ?? "");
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
  const t = useContext(Words);
  if (useContext(GuestSession) && e?.status === 403) return <GuestNotice />;
  const info = e?.info;
  // 409는 서버가 이유를 준다(CONFLICT_STATE). 이미 끝난 일(ALREADY_DONE)이거나 문구가 없을 때만 고정 문구.
  const said =
    e?.status === 403
      ? t("이 화면을 볼 권한이 없습니다")
      : e?.status === 409
        ? info?.code !== "ALREADY_DONE" && info?.message
          ? info.message
          : t("이미 처리된 민원입니다")
        : e?.status === 429
          ? t("잠시 뒤에 다시 보내 주세요(") +
            `${duration(Math.ceil((info?.retry_after_s ?? 60) / 60))} 뒤`.replace(
              /시간|분 뒤/g,
              t,
            ) +
            t(")")
          : e?.message
            ? t(e.message)
            : t("인터넷 연결을 확인해 주세요");
  // 서버가 준 문구는 한국어다. 외국어 화면(번역 사전이 있는 경우)에서는 코드에 맞는 번역 문구나 일반 문구로 바꾼다.
  const msg =
    /[가-힣]/.test(said) && t("다시 시도") !== "다시 시도"
      ? t(
          info?.code === "VALIDATION_FAILED"
            ? "입력한 값을 확인해 주세요"
            : isClosedZone(e)
              ? "지금은 이 구역에서 민원을 받지 않습니다"
              : e?.status === 409 && /회신이 온 뒤/.test(said)
                ? "회신이 온 뒤에 남길 수 있어요"
                : "요청을 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요",
        )
      : said;
  return (
    <div role="alert" id={id} className="problem stack">
      <strong>{children ?? msg}</strong>
      {info?.fields?.map(
        (f, i) =>
          !msg.includes(t(reason[f.reason])) && (
            <span key={i}>{t(reason[f.reason])}</span>
          ),
      )}
      {retry && <Button onClick={retry}>{t("다시 시도")}</Button>}
      {info?.request_id && (
        <small>
          {t("문의 번호")} {info.request_id}
        </small>
      )}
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
