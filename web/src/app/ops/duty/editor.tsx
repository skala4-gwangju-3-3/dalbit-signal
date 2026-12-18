import { useState } from "react";
import { WriteButton as Button, Dialog, ErrorState } from "@/components/ui";
import { at, span, type Slot } from "@/lib/duty";
import { clock, formatTime } from "@/lib/time";
import type { S } from "@/lib/labels";

export type Selection = { date: string; shift?: S["RosterShift"] };
const times = Array.from(
  { length: 48 },
  (_, i) =>
    `${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`,
);
const templates = [
  ["18:00", "22:00"],
  ["22:00", "02:00"],
  ["02:00", "06:00"],
];

export default function Editor({
  selection,
  dates,
  people,
  close,
  save,
}: {
  selection: Selection;
  dates: string[];
  people: S["DutyPerson"][];
  close: () => void;
  save: (change?: Slot) => Promise<void>;
}) {
  const { shift } = selection;
  const [date, setDate] = useState(selection.date);
  const [start, setStart] = useState(shift ? clock(shift.starts_at) : "18:00");
  const [end, setEnd] = useState(shift ? clock(shift.ends_at) : "22:00");
  const [primary, assign] = useState(shift?.user_id ?? "");
  const [backup, reserve] = useState(shift?.backup_user_id ?? "");
  const [removing, remove] = useState(false);
  const [error, fail] = useState<unknown>();
  const [busy, set] = useState(false);
  async function submit() {
    if (busy) return;
    set(true);
    fail(null);
    try {
      await save(
        removing
          ? undefined
          : {
              ...span(date, start, end),
              user_id: primary,
              backup_user_id: backup || null,
            },
      );
    } catch (e) {
      fail(e);
      set(false);
    }
  }
  // An automatic handover can leave a non-half-hour boundary. Show its exact
  // value until the operator explicitly picks one of the half-hour slots.
  const timeOptions = (value: string) =>
    [...new Set([...times, value])]
      .sort()
      .map((t) => <option key={t}>{t}</option>);
  const options = (exclude?: string) =>
    people
      .filter((p) => p.user_id !== exclude)
      .map((p) => (
        <option key={p.user_id} value={p.user_id}>
          {p.display_name} · {p.push_devices ? "알림 켜짐" : "알림 꺼짐"}
        </option>
      ));
  return (
    <Dialog
      title={removing ? "근무 삭제" : shift ? "근무 수정" : "근무 추가"}
      close={close}
    >
      {removing && shift ? (
        <p>
          {formatTime(shift.starts_at, "date")} {clock(shift.starts_at)}~
          {clock(shift.ends_at)} {shift.user_name} 근무를 삭제할까요?
        </p>
      ) : (
        <fieldset className="shift-form" disabled={busy}>
          <label>
            날짜
            <select value={date} onChange={(e) => setDate(e.target.value)}>
              {dates.map((d) => (
                <option key={d} value={d}>
                  {formatTime(at(d), "date")}
                </option>
              ))}
            </select>
          </label>
          <div className="templates" role="group" aria-label="빠른 시간 선택">
            {templates.map(([a, b]) => (
              <Button
                key={a}
                aria-pressed={a === start && b === end}
                onClick={() => {
                  setStart(a);
                  setEnd(b);
                }}
              >
                {a.slice(0, 2)}~{b.slice(0, 2)}
              </Button>
            ))}
          </div>
          <div className="times">
            <label>
              시작 시각
              <select value={start} onChange={(e) => setStart(e.target.value)}>
                {timeOptions(start)}
              </select>
            </label>
            <label>
              끝 시각
              <select value={end} onChange={(e) => setEnd(e.target.value)}>
                {timeOptions(end)}
              </select>
            </label>
          </div>
          {end <= start && (
            <small aria-live="polite">다음 날 {end}에 끝나요.</small>
          )}
          <label>
            당번
            <select
              value={primary}
              onChange={(e) => {
                assign(e.target.value);
                if (backup === e.target.value) reserve("");
              }}
            >
              <option value="">당번 선택</option>
              {options()}
            </select>
          </label>
          <label>
            예비 당번 (선택)
            <select value={backup} onChange={(e) => reserve(e.target.value)}>
              <option value="">없음</option>
              {options(primary)}
            </select>
          </label>
          {!people.length && (
            <p role="alert">
              이 상권에 배정된 당번이 없어요. 담당자 등록을 확인해 주세요.
            </p>
          )}
          {people.some(
            (p) => [primary, backup].includes(p.user_id) && !p.push_devices,
          ) && (
            <small className="gap-label" aria-live="polite">
              알림 꺼짐 · 근무 전에 알림을 켜도록 안내해 주세요.
            </small>
          )}
        </fieldset>
      )}
      {error != null && <ErrorState error={error} />}
      <div className="row between">
        {shift && (
          <Button
            disabled={busy}
            onClick={() => {
              remove(!removing);
              fail(null);
            }}
          >
            {removing ? "취소" : "삭제"}
          </Button>
        )}
        <Button
          className={removing ? "danger" : "primary"}
          busy={busy && "저장 중…"}
          disabled={!removing && !primary}
          onClick={submit}
        >
          {removing ? "삭제 확인" : "저장"}
        </Button>
      </div>
    </Dialog>
  );
}
