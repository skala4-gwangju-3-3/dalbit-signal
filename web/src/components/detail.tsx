"use client";
import { Select } from "./ui/select";
import {
  useContext,
  useState,
  useRef,
  useEffect,
  type ComponentProps,
  type FormEvent,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { api, result, csrf, Problem, getAreas } from "@/lib/api/client";
import {
  keys,
  resolve,
  hide,
  category,
  urgency,
  review,
  source,
  type S,
} from "@/lib/labels";
import { recommendedOwner } from "@/lib/handoff";
import { forgetReplyDraft, rememberReplyDraft, restoreReplyDraft, type ReplyDraft } from "@/lib/reply-draft";
import { ReplyMailStatus } from "@/components/reply-email";
import { dateClock, receivedAt, interval } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { GuestMessage, GuestSession, WriteButton, Badge, Card, Dialog, ErrorState, Wait, Field, TextArea } from "./ui";
import { Countdown, Timeline } from "./ui/data-parts";
import { Labels, ReportLocation } from "./staff";
import { updateView } from "@/lib/view";
function Button(props: ComponentProps<typeof WriteButton>) {
  const guest = useContext(GuestSession);
  const label =
    guest && typeof props.children === "string"
      ? `${props.children} · 보기 전용`
      : undefined;
  return <WriteButton aria-label={label} {...props} />;
}
export function useAction(id: string) {
  const guest = useContext(GuestSession);
  const client = useQueryClient();
  const [busy, set] = useState(false);
  const [failure, fail] = useState<{ error: unknown; where: string } | null>();
  const lock = useRef(false);
  // 창을 닫을 때마다 올린다. 닫기 전에 보낸 창의 요청이 뒤늦게 실패해도 그 오류를 새로 띄우지 않는다.
  const closed = useRef(0);
  const params = { path: { id }, header: csrf };
  // where: 오류를 보여 줄 자리. "window"는 고치기·가리기 같은 창, 그 밖은 회신 칸이다.
  // what: 창에서 한 작업 이름. 창을 닫은 뒤에 실패하면 토스트에 이 이름을 넣는다.
  async function act(job: () => Promise<S["ReportDetail"]>, done?: () => void, where = "reply", what = "") {
    if (guest || lock.current) return;
    lock.current = true;
    const opened = closed.current;
    set(true);
    fail(null);
    try {
      const next = await job();
      await client.cancelQueries({ queryKey: ["detail", id] });
      client.setQueryData(["detail", id], next);
      done?.();
      await client.invalidateQueries({ queryKey: ["reports"] });
    } catch (e) {
      const late = where === "window" && opened !== closed.current;
      if (!late) fail({ error: e, where });
      // 창을 닫은 뒤에 난 실패는 다음에 연 창이나 회신 칸에 그리지 않고, 어느 작업이 왜 실패했는지 토스트로만 알린다(409는 아래 토스트가 맡는다).
      else if (!(e instanceof Problem && e.status === 409))
        toast(`${what || "저장"}: 저장하지 못했어요. ${e instanceof Error ? e.message : "잠시 뒤 다시 시도해 주세요"}`);
      if (e instanceof Problem && e.status === 409) {
        // 서버가 이유를 준 409(CONFLICT_STATE)는 그 문구를, 이미 끝난 일(ALREADY_DONE)은 기존 문구를 쓴다.
        toast(e.info?.code !== "ALREADY_DONE" && e.info?.message ? e.info.message : "이미 처리된 민원입니다");
        void client.invalidateQueries({ queryKey: ["detail", id] });
        void client.invalidateQueries({ queryKey: ["reports"] });
      }
    } finally {
      set(false);
      lock.current = false;
    }
  }
  const error = failure?.error;
  return {
    act,
    params,
    busy,
    error,
    // 오류가 난 자리(창 또는 회신 칸). 창 오류는 창 안에서만, 회신 오류는 회신 칸에서만 그린다.
    where: failure?.where,
    clear: () => {
      closed.current++;
      fail(undefined);
    },
  };
}
function Undo({ r }: { r: S["ReportDetail"] }) {
  const { act, busy, error, params } = useAction(r.id);
  const [expired, set] = useState(false);
  const ev = r.events.findLast(
    (x) => x.type === "acked" || x.type === "resolved",
  );
  useEffect(() => {
    const timer = setTimeout(
      () => set(true),
      Math.max(0, Date.parse(r.undo_until!) - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [r.undo_until]);
  return expired || !ev ? null : (
    <>
      <Button
        busy={busy}
        onClick={() =>
          act(() =>
            result(
              api.POST("/api/v1/reports/{id}/undo", {
                params,
                body: { event_id: ev.id },
              }),
            ),
          )
        }
      >
        되돌리기
      </Button>
      {error != null && <ErrorState error={error} />}
    </>
  );
}
function detailQuery(id: string) {
  return {
    queryKey: ["detail", id],
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      result(
        api.GET("/api/v1/reports/{id}", { signal, params: { path: { id } } }),
      ),
  };
}
export function Handle({
  row,
  onResolved,
}: {
  row: S["ReportCore"];
  onResolved?: (until?: string | null) => void;
}) {
  const client = useQueryClient();
  const { params, act, busy, error } = useAction(row.id);
  const [open, show] = useState(false);
  const [memo, write] = useState("");
  const nextAction = useRef<HTMLButtonElement>(null);
  const follow = useRef(false);
  useEffect(() => {
    if (!busy && follow.current) {
      follow.current = false;
      if (
        document.activeElement === document.body ||
        document.activeElement?.closest(".handle")
      )
        nextAction.current?.focus();
    }
  }, [busy]);
  const cached = useQuery<S["ReportDetail"]>({
    ...detailQuery(row.id),
    enabled: false,
  }).data;
  const r =
    cached && Date.parse(cached.updated_at) >= Date.parse(row.updated_at)
      ? cached
      : row;
  return (
    <div className="stack handle">
      {["assigned", "received"].includes(r.status) ? (
        <Button
          className="primary big"
          busy={busy}
          ref={nextAction}
          onClick={() => {
            follow.current = true;
            void act(() =>
              result(api.POST("/api/v1/reports/{id}/ack", { params })),
            );
          }}
        >
          열람 확인
        </Button>
      ) : r.status === "acked" ? (
        <Button
          ref={nextAction}
          className="primary big"
          busy={busy}
          onClick={() => show(true)}
        >
          조치 완료
        </Button>
      ) : null}
      {open && (
        <Dialog title="어떻게 조치했나요?" close={() => show(false)}>
          <Field
            label="메모 (선택)"
            value={memo}
            maxLength={200}
            onChange={(e) => write(e.target.value)}
          />
          {keys(resolve).map((code) => (
            <Button
              key={code}
              busy={busy}
              onClick={() =>
                act(
                  () =>
                    result(
                      api.POST("/api/v1/reports/{id}/resolve", {
                        params,
                        body: { code, memo },
                      }),
                    ),
                  () => {
                    show(false);
                    onResolved?.(
                      client.getQueryData<S["ReportDetail"]>(["detail", row.id])
                        ?.undo_until,
                    );
                  },
                )
              }
            >
              {resolve[code]}
            </Button>
          ))}
          {error != null && <ErrorState error={error} />}
        </Dialog>
      )}
      {cached === r && cached?.undo_until && (
        <Undo key={cached.undo_until} r={cached} />
      )}
      {!open && error != null && <ErrorState error={error} />}
    </div>
  );
}
function Age({ r }: { r: S["ReportCore"] }) {
  const { params, act, busy, error } = useAction(r.id);
  return (
    <details className="time-tools">
      <summary>시간 이동</summary>
      <div className="row age">
        {([1200, 1441, 0] as const).map((minutes, i) => (
          <Button
            busy={busy}
            key={i}
            onClick={() =>
              act(() =>
                result(
                  api.POST("/api/v1/demo/reports/{id}/age", {
                    params,
                    body: { minutes },
                  }),
                ),
              )
            }
          >
            {["+20시간", "+24시간", "되돌리기"][i]}
          </Button>
        ))}
        {r.demo_status_path?.startsWith("/s/") && (
          <a target="_blank" rel="noreferrer" href={r.demo_status_path}>
            민원인 화면 열기
          </a>
        )}
        {error != null && <ErrorState error={error} />}
      </div>
    </details>
  );
}
export function Detail({
  id,
  me,
  statusPath,
}: {
  id: string;
  me: S["Me"];
  statusPath?: string | null;
}) {
  const q = useQuery({
    ...detailQuery(id),
    refetchInterval: interval(me.poll.staff_ms),
  });
  const r = q.data;
  const merchant = me.role === "merchant";
  const masked = merchant && r?.is_flagged;
  const missing = q.error instanceof Problem && q.error.status === 404;
  const denied =
    me.read_only && q.error instanceof Problem && q.error.status === 403;
  useEffect(() => {
    // A forbidden detail must not leave an empty drawer polling the same 403.
    if (denied) toast(<GuestMessage />, { id: "guest-denied" });
    if (
      (missing || denied) &&
      new URLSearchParams(location.search).get("report") === id
    )
      updateView({ report: undefined });
  }, [id, missing, denied]);
  if (missing || denied) return null;
  if (!r || (q.error instanceof Problem && q.error.status === 403))
    return <Wait q={q} />;
  const events = me.read_only
    ? r.events.filter(
        (e) => e.type !== "demo_aged" && e.type !== "demo_reverted",
      )
    : r.events;
  return (
    <div className="stack">
      {q.error && <Wait q={q} />}
      <div className="report-heading">
        <h2>
          {masked
            ? "상생지원단이 확인 중입니다"
            : r.summary_ko || `${category[r.category]} 민원`}
          <ReportLocation r={r} />
        </h2>
        <div className="row">
          <Labels r={r}>
            {(r.is_synthetic || r.is_demo_case) && (
              <Badge tone="shift">
                가상 민원
                {!me.read_only &&
                  r.is_demo_case &&
                  r.demo_shift_min > 0 &&
                  ` · 시간 이동 +${formatNumber(Math.floor(r.demo_shift_min / 60))}시간`}
              </Badge>
            )}
          </Labels>
          {!merchant && (
            <small className="classification">
              {source[r.ai_source]}
              {(r.ai_source === "ai" || r.ai_source === "cache") &&
                r.ai_confidence != null &&
                ` (확신도 ${Math.round(r.ai_confidence * 100)}%)`}
            </small>
          )}
        </div>
        {!merchant &&
          r.review_reasons.map((reason) => (
            <span key={reason}>{review[reason]}</span>
          ))}
        {!merchant && !masked && (
          <small className="handoff-hint">
            추천 담당: {recommendedOwner(r.category, r.urgency)}
          </small>
        )}
        {r.group_size > 1 && (
          <small>같은 민원 {formatNumber(r.group_size)}건</small>
        )}
      </div>
      {!merchant && (
        <>
          <Card>
            <div className="row">
              <h3>배정 가게</h3>
              <small>가상 상호</small>
            </div>
            {r.stores.map((s) => (
              <small key={s.id} className="assigned-store">
                <span>{s.display_name}</span>
                {s.category?.trim() && <span>{s.category}</span>}
              </small>
            ))}
          </Card>
          <div>
            {(["ack", "action", "reply"] as const).map((k, i) => {
              const d = r.deadlines[k];
              const label = ["열람", "조치", "회신"][i];
              return (
                <div key={k} className="row between deadline">
                  {d.state === "done" ? (
                    <span>
                      {label} 완료
                      {d.done_at && (
                        <time dateTime={d.done_at}>
                          {" "}
                          {receivedAt(d.done_at, me.server_time)}
                        </time>
                      )}
                    </span>
                  ) : (
                    <>
                      <span>
                        {label} 기한 {receivedAt(d.due_at, me.server_time)}
                      </span>
                      <Countdown deadline={d} />
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
      {me.role !== "gu" && <Handle row={r} />}
      {["duty", "ops"].includes(me.role) ? (
        <Review key={r.id} r={r} />
      ) : (
        !masked &&
        r.text_masked && <div className="excerpt">{r.text_masked}</div>
      )}
      {r.replies.approved.map((reply) => (
        <p className="reply" key={reply.approved_at}>
          {reply.text}
        </p>
      ))}
      <h3>처리 기록</h3>
      {me.read_only && !events.length ? (
        <small>표시할 처리 기록이 없어요.</small>
      ) : (
        <Timeline now={me.server_time} items={events} />
      )}
      {!me.read_only && me.role === "ops" && me.demo_mode && r.is_demo_case && (
        <Age r={{ ...r, demo_status_path: r.demo_status_path ?? statusPath }} />
      )}
    </div>
  );
}
const reviewLabels = {
  고치기: "분류 고치기",
  가리기: "개인정보 가리기",
  숨기기: "민원 숨기기",
  "지자체 이관하기": "지자체 이관하기",
};
function Review({ r }: { r: S["ReportDetail"] }) {
  const guest = !!useContext(GuestSession);
  const { act, params, busy, error, where, clear } = useAction(r.id);
  const [mode, set] = useState<keyof typeof reviewLabels | "">("");
  // 쓰던 회신 글은 민원별로 이 탭에 보관한다(src/lib/reply-draft.ts). 세션이 끊겨 로그인 화면에 다녀와도 이어 쓴다.
  // 글은 계정(user_id)별로 보관한다. 다른 직원이 같은 탭에서 이어 로그인해도 앞 사람의 글을 보지 않는다(me가 오면 되살린다).
  const me = useQuery<S["Me"]>({ queryKey: ["me"], enabled: false }).data;
  const owner = guest ? undefined : me?.user_id;
  const [saved, setSaved] = useState<ReplyDraft>();
  const [message, setMessage] = useState<string | undefined>();
  const [ko, setKo] = useState<string | undefined>();
  const mine = useRef({ text: "", text_ko: "" });
  const restored = useRef("");
  useEffect(() => {
    if (!owner || restored.current === `${owner}/${r.id}`) return;
    restored.current = `${owner}/${r.id}`;
    const draft = restoreReplyDraft(owner, r.id);
    if (!draft || mine.current.text || mine.current.text_ko) return;
    mine.current = draft;
    setSaved(draft);
    setMessage(draft.text);
    setKo(draft.text_ko);
  }, [owner, r.id]);
  function keep(next: Partial<{ text: string; text_ko: string }>) {
    // 지금 화면에 보이는 두 칸 위에 합친다. 손대지 않은 칸을 ""로 덮지 않는다(서버 초안 값 포함).
    mine.current = { text, text_ko, ...next };
    if (owner) rememberReplyDraft(owner, r.id, mine.current);
  }
  const write = (v: string) => {
    setMessage(v);
    keep({ text: v });
  };
  const translate = (v: string) => {
    setKo(v);
    keep({ text_ko: v });
  };
  const [kind, confirm] = useState<S["ReplyRequest"]["kind"]>();
  const [drafting, lock] = useState(false);
  const [draftErr, fail] = useState<unknown>();
  const [template, mark] = useState(false);
  const mask = useRef<HTMLTextAreaElement>(null);
  const [warning, warn] = useState("");
  const text = message ?? r.replies.draft?.text ?? "";
  const text_ko = ko ?? r.replies.draft?.text_ko ?? "";
  const closed = ["replied", "hidden"].includes(r.status);
  const handedAt = r.events.findLast(
    (x) => x.type === "escalated" || x.type === "auto_escalated",
  )?.at;
  const approvalHint = guest
    ? "보기 전용"
    : !["resolved", "escalated"].includes(r.status)
      ? "조치가 끝나면 승인할 수 있습니다"
      : drafting
        ? "초안 작성이 끝나면 승인할 수 있습니다"
        : text.trim().length < 5
          ? "회신 글을 5자 이상 써 주세요"
          : "";
  const areas = useQuery({
    queryKey: ["areas"],
    queryFn: getAreas,
    enabled: mode === "고치기",
  });
  const stores = areas.data?.areas.flatMap((a) => a.stores) ?? [];
  async function draft() {
    if (guest) return;
    lock(true);
    fail(null);
    try {
      const d = await result(
        api.POST("/api/v1/reports/{id}/reply-draft", { params }),
      );
      // 두 칸을 한 번에 보관한다. 하나씩 보관하면 둘째가 첫째의 새 글을 누르기 전 글로 덮는다.
      setMessage(d.text);
      setKo(d.text_ko ?? "");
      keep({ text: d.text, text_ko: d.text_ko ?? "" });
      mark(d.source === "template");
    } catch (e) {
      fail(e);
    } finally {
      lock(false);
    }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const reason = String(f.get("reason"));
    const close = () => set("");
    if (mode === "가리기") {
      const el = mask.current!;
      const start = Array.from(el.value.slice(0, el.selectionStart)).length;
      const end = Array.from(el.value.slice(0, el.selectionEnd)).length;
      if (start === end) {
        warn("가릴 글을 먼저 선택하세요");
        return;
      }
      void act(
        () =>
          result(
            api.POST("/api/v1/reports/{id}/mask", {
              params,
              body: { spans: [{ start, end }] },
            }),
          ),
        close,
        "window",
        "가리기",
      );
    }
    if (mode === "숨기기")
      void act(
        () =>
          result(
            api.POST("/api/v1/reports/{id}/hide", {
              params,
              body: { reason: reason as S["HideReason"] },
            }),
          ),
        close,
        "window",
        "숨기기",
      );
    if (mode === "지자체 이관하기")
      void act(
        () =>
          result(
            api.POST("/api/v1/reports/{id}/escalate", {
              params,
              body: { reason },
            }),
          ),
        close,
        "window",
        "지자체 이관",
      );
    if (mode === "고치기")
      void act(
        () =>
          result(
            api.POST("/api/v1/reports/{id}/reassign", {
              params,
              body: {
                reason,
                category: f.get("category") as S["Category"],
                urgency: f.get("urgency") as S["Urgency"],
                summary_ko: String(f.get("summary")),
                store_ids: f.getAll("store").map(String),
              },
            }),
          ),
        close,
        "window",
        "고치기",
      );
  }
  return (
    <>
      {r.text_masked && <div className="excerpt">{r.text_masked}</div>}
      {!closed && (
        <>
          <div className="row review-actions">
            {keys(reviewLabels).map((m) =>
              m === "지자체 이관하기" && r.status === "escalated" ? (
                <Badge key={m} tone="shift">
                  지자체에 넘김{handedAt ? ` · ${dateClock(handedAt)}` : ""}
                </Badge>
              ) : (
                <Button
                  key={m}
                  onClick={() => {
                    set(m);
                    warn("");
                  }}
                >
                  {reviewLabels[m]}
                </Button>
              ),
            )}
          </div>
          {!guest && mode && (
            <Dialog
              title={reviewLabels[mode]}
              close={() => {
                set("");
                clear();
              }}
            >
              <form className="stack" onSubmit={submit}>
                {mode === "고치기" && (
                  <>
                    <div className="edit-kinds">
                      <div className="field">
                        유형
                        <Select
                          label="유형"
                          name="category"
                          options={keys(category)}
                          labels={category}
                          defaultValue={r.category}
                        />
                      </div>
                      <div className="field">
                        긴급도
                        <Select
                          label="긴급도"
                          name="urgency"
                          options={keys(urgency)}
                          labels={urgency}
                          defaultValue={r.urgency}
                        />
                      </div>
                    </div>
                    <label>
                      요약
                      <textarea
                        name="summary"
                        rows={2}
                        required
                        maxLength={120}
                        defaultValue={r.summary_ko ?? ""}
                      />
                    </label>
                    <fieldset className="store-options">
                      <legend>배정 가게 · 가상 상호 (최대 5곳)</legend>
                      {!areas.data ? (
                        <Wait q={areas} />
                      ) : (
                        stores
                          .filter(
                            (s) =>
                              s.zone_id === r.zone_id ||
                              r.stores.some((x) => x.id === s.id),
                          )
                          .map((s) => (
                            <label className="row" key={s.id}>
                              <input
                                type="checkbox"
                                name="store"
                                value={s.id}
                                defaultChecked={r.stores.some(
                                  (x) => x.id === s.id,
                                )}
                              />
                              {s.display_name}
                            </label>
                          ))
                      )}
                    </fieldset>
                  </>
                )}
                {mode === "가리기" ? (
                  <>
                    <label>
                      가릴 부분을 선택하세요
                      <textarea
                        readOnly
                        rows={5}
                        ref={mask}
                        value={r.text_masked ?? ""}
                      />
                    </label>
                    <p role="status">{warning}</p>
                  </>
                ) : mode === "숨기기" ? (
                  <div className="field">
                    이유
                    <Select
                      label="이유"
                      name="reason"
                      options={keys(hide)}
                      labels={hide}
                    />
                  </div>
                ) : mode === "지자체 이관하기" ? (
                  <>
                    <p>지자체 담당자에게 이관 알림이 갑니다.</p>
                    <p className="handoff-hint">
                      추천 담당: {recommendedOwner(r.category, r.urgency)}{" "}
                      (지자체마다 부서 이름이 달라요)
                    </p>
                    <Field
                      label="이유"
                      name="reason"
                      placeholder="반복 소음, 현장 조치로 해결 안 됨"
                      maxLength={200}
                      required
                    />
                  </>
                ) : (
                  <Field label="이유" name="reason" maxLength={200} required />
                )}
                {error != null && where === "window" && <ErrorState error={error} />}
                <Button
                  type="submit"
                  busy={busy}
                  disabled={mode === "고치기" && !areas.data}
                  className="primary"
                >
                  {mode === "지자체 이관하기" ? mode : "저장"}
                </Button>
              </form>
            </Dialog>
          )}
          <Card>
            <div className="row between">
              <h3>민원인에게 회신</h3>
              <Button busy={drafting && "작성 중"} onClick={draft}>
                초안 만들기
              </Button>
            </div>
            {r.reply_mail && <ReplyMailStatus mail={r.reply_mail} />}
            {(template || r.replies.draft?.source === "template") && (
              <Badge>기본 문안</Badge>
            )}
            {draftErr != null && <ErrorState error={draftErr} retry={draft} />}
            {guest ? (
              <>
                {text ? (
                  <>
                    <TextArea
                      label="회신 초안 (읽기 전용)"
                      rows={5}
                      value={text}
                      readOnly
                    />
                    {r.lang !== "ko" && text_ko && (
                      <TextArea
                        label="한국어 회신 (읽기 전용)"
                        value={text_ko}
                        readOnly
                      />
                    )}
                  </>
                ) : null}
                <p>직원 로그인 후 회신을 작성할 수 있어요.</p>
              </>
            ) : (
              <>
                <TextArea
                  label="회신 글"
                  rows={5}
                  value={text}
                  maxLength={600}
                  readOnly={drafting}
                  onChange={(e) => write(e.target.value)}
                  issue={
                    !mode && error != null && where !== "window" ? (
                      <ErrorState error={error} />
                    ) : undefined
                  }
                />
                {r.lang !== "ko" && (
                  <TextArea
                    label="한국어 회신"
                    value={text_ko}
                    maxLength={600}
                    onChange={(e) => translate(e.target.value)}
                  />
                )}
              </>
            )}
            <div className="row">
              <Button
                disabled={text.trim().length < 5 || drafting}
                onClick={() => confirm("progress")}
              >
                진행 안내 보내기
              </Button>
              <Button
                className="primary"
                disabled={!!approvalHint}
                aria-describedby={approvalHint ? "approval-hint" : undefined}
                onClick={() => confirm("final")}
              >
                회신 승인
              </Button>
            </div>
            {approvalHint && <small id="approval-hint">{approvalHint}</small>}
            {saved && message === saved.text && (
              <small>쓰던 회신 글을 이어서 불러왔어요</small>
            )}
            {kind && (
              <Dialog
                title="이 글로 민원인에게 회신합니다"
                close={() => confirm(undefined)}
              >
                <p>{text}</p>
                <Button
                  className="primary"
                  busy={busy}
                  onClick={async () => {
                    await act(
                      () =>
                        result(
                          api.POST("/api/v1/reports/{id}/reply", {
                            params,
                            body: { kind, text, text_ko: text_ko || null },
                          }),
                        ),
                      () => {
                        setMessage("");
                        setKo("");
                        keep({ text: "", text_ko: "" });
                        if (owner) forgetReplyDraft(owner, r.id);
                        toast("회신을 보냈습니다");
                      },
                    );
                    confirm(undefined);
                  }}
                >
                  {kind === "final" ? "회신 승인" : "진행 안내 보내기"}
                </Button>
              </Dialog>
            )}
          </Card>
        </>
      )}
    </>
  );
}
