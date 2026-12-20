"use client";
import { type S, level, events, step } from "@/lib/labels";
import { clock, receivedAt, remaining } from "@/lib/time";

// ui/index.tsx에서 떼어 냈다. 직원 화면에서만 쓰는 신호등·타임라인·단계·기한 표시라서,
// 민원인 화면(/r)의 첫 로드에 라벨·시간 표가 딸려 오지 않게 한다.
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

export function Timeline({
  now,
  at,
  items,
  t = (s) => s,
}: {
  t?: (s: string) => string;
  now?: string;
  // 시각 표기를 직접 정한다(시민 화면: 다른 날이면 날짜 포함, 언어별).
  at?: (iso: string) => string;
  items: (S["TimelineItem"] | S["ReportEvent"])[];
}) {
  return (
    <ol className="timeline">
      {items.map((e, i) => (
        <li key={i}>
          <time dateTime={e.at}>
            {at ? at(e.at) : now ? receivedAt(e.at, now) : clock(e.at)}
          </time>
          {t(events["type" in e ? e.type : e.kind])}
        </li>
      ))}
    </ol>
  );
}

export function StepBar({
  report,
  at = clock,
  t = (s) => s,
}: {
  t?: (s: string) => string;
  at?: (iso: string) => string;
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
          <small>{s.done_at ? at(s.done_at) : t("대기")}</small>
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
