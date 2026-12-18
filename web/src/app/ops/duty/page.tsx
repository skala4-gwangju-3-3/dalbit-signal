"use client";
import { useContext, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { AreaSelect, Staff } from "@/components/staff";
import { DutySummary, useDuty } from "@/components/duty";
import { Button, GuestSession, Wait, WriteButton } from "@/components/ui";
import { api, csrf, Problem, result } from "@/lib/api/client";
import { replaceWeek, week, type Slot } from "@/lib/duty";
import type { S } from "@/lib/labels";
import { clock, day, formatTime } from "@/lib/time";
import { useView, updateView } from "@/lib/view";
import Editor, { type Selection } from "./editor";
import "./roster.css";

export default function Page() {
  return (
    <Staff allow={["ops", "duty", "gu"]}>{(me) => <Schedule me={me} />}</Staff>
  );
}

function Schedule({ me }: { me: S["Me"] }) {
  const { area } = useView(me);
  const [offset, move] = useState(0);
  const duty = useDuty(me);
  const now = duty.data?.server_time ?? me.server_time;
  const info = duty.data?.items.find((a) => a.area_id === area);
  const { dates, from, to } = week(now, offset);
  const label = (date: string) => formatTime(date, "date", now);
  return (
    <main className="wrap stack roster">
      <div className="row between">
        <div className="row">
          <h1>근무표</h1>
          <AreaSelect
            me={me}
            value={area}
            change={(area) => updateView({ area })}
          />
        </div>
        {/* 둘러보기 운영 역할도 바꿀 수 없으니 같은 안내를 보여 준다(점선 버튼의 이유). */}
        {(me.role !== "ops" || me.read_only) && (
          <small>보기 전용 · 운영 담당자만 바꿀 수 있어요</small>
        )}
      </div>
      {duty.error ? (
        <Wait q={duty} />
      ) : (
        info && <DutySummary info={info} now={now} />
      )}
      <div className="week-nav row between">
        <h2 aria-live="polite">
          {label(dates[0])} ~ {label(dates[6])}
        </h2>
        <div className="row">
          <Button onClick={() => move(offset - 1)}>이전 주</Button>
          <Button onClick={() => move(0)} disabled={!offset}>
            이번 주
          </Button>
          <Button onClick={() => move(offset + 1)}>다음 주</Button>
        </div>
      </div>
      <Board
        key={area + from}
        query={{ area_id: area, from, to }}
        dates={dates}
        now={now}
        gaps={info?.gaps ?? []}
        editable={me.role === "ops"}
      />
    </main>
  );
}

type Range = Pick<S["DutyRoster"], "area_id" | "from" | "to">;
function Board({
  query,
  dates,
  now,
  gaps,
  editable,
}: {
  query: Range;
  dates: string[];
  now: string;
  gaps: S["DutyGap"][];
  editable: boolean;
}) {
  const client = useQueryClient();
  const guest = useContext(GuestSession);
  const [selection, edit] = useState<Selection>();
  const queryKey = ["roster", query];
  const load = (to: string) =>
    result(
      api.GET("/api/v1/duty/roster", { params: { query: { ...query, to } } }),
    );
  const q = useQuery({
    queryKey,
    queryFn: () => load(query.to),
    refetchOnWindowFocus: !selection,
  });
  const data = q.data;
  if (!data || q.error) return <Wait q={q} />;
  const roster = data;
  const today = day(now);
  async function save(change?: Slot) {
    // Replacing the entire week must not silently discard another operator's edits.
    const body = replaceWeek(roster, selection?.shift?.id, change);
    const latest = await load(body.to);
    if (
      latest.items.some((s) => Date.parse(s.starts_at) >= Date.parse(query.to))
    ) {
      const error = new Problem(422);
      error.message = "다음 주 근무와 겹쳐요. 끝 시각을 앞당겨 주세요.";
      throw error;
    }
    if (JSON.stringify(latest.items) !== JSON.stringify(roster.items)) {
      client.setQueryData(queryKey, { ...latest, ...query });
      edit(undefined);
      toast("근무표가 바뀌었어요. 새 표를 확인하고 다시 저장해 주세요.");
      return;
    }
    const updated = await result(
      api.PUT("/api/v1/duty/roster", {
        params: { header: csrf },
        body,
      }),
    );
    client.setQueryData(queryKey, { ...updated, ...query });
    void client.invalidateQueries({ queryKey: ["duty-now"] });
    edit(undefined);
    toast(change ? "근무를 저장했어요" : "근무를 삭제했어요");
  }
  const devices = new Map(
    guest ? [] : roster.people.map((p) => [p.user_id, p.push_devices]),
  );
  const hasAlertsOff = roster.items.some(
    (s) =>
      devices.get(s.user_id) === 0 ||
      (s.backup_user_id && devices.get(s.backup_user_id) === 0),
  );
  const device = (id: string | null) => {
    if (!id || !devices.has(id)) return null;
    return <small>{devices.get(id) ? "알림 켜짐" : "알림 꺼짐"}</small>;
  };
  return (
    <>
      <div className="row between">
        <small>서울 시각 · 자정을 넘는 근무는 시작한 날에 표시해요.</small>
        {editable && (
          <WriteButton
            className="primary"
            onClick={() =>
              edit({ date: dates.includes(today) ? today : dates[0] })
            }
          >
            근무 추가
          </WriteButton>
        )}
      </div>
      {hasAlertsOff && (
        <small>알림이 꺼진 상생지원단은 근무 전에 알림을 켜 주세요.</small>
      )}
      <div className="week-grid">
        {dates.map((date) => {
          const slots = roster.items.filter(
            (s) =>
              day(s.starts_at) === date ||
              (date === dates[0] &&
                Date.parse(s.starts_at) < Date.parse(query.from)),
          );
          const empty = gaps.filter((gap) => day(gap.starts_at) === date);
          const title = formatTime(date, "date", date);
          return (
            <section
              key={date}
              className="day-column"
              aria-current={date === today ? "date" : undefined}
            >
              <h3>
                {title}
                {date === today && <small>오늘</small>}
              </h3>
              <div className="slots">
                {slots.map((shift) => {
                  const active =
                    Date.parse(shift.starts_at) <= Date.parse(now) &&
                    Date.parse(now) < Date.parse(shift.ends_at);
                  const carry = day(shift.starts_at) !== date;
                  const time = `${carry ? "00:00" : clock(shift.starts_at)}~${clock(shift.ends_at)}`;
                  return (
                    <div
                      className="shift"
                      key={shift.id}
                      aria-current={active ? "time" : undefined}
                    >
                      {active && <strong>근무 중</strong>}
                      {editable && !carry ? (
                        <WriteButton
                          aria-label={`${title} ${time} ${shift.user_name} 근무 수정`}
                          onClick={() => edit({ date, shift })}
                        >
                          {time}
                        </WriteButton>
                      ) : (
                        <b>{time}</b>
                      )}
                      {carry ? (
                        <small>지난주부터 이어짐</small>
                      ) : (
                        day(shift.ends_at) !== date && (
                          <small>다음 날 종료</small>
                        )
                      )}
                      <div>
                        상생지원단 {shift.user_name} {device(shift.user_id)}
                      </div>
                      <div>
                        예비 {shift.backup_user_name || "없음"}{" "}
                        {device(shift.backup_user_id)}
                      </div>
                    </div>
                  );
                })}
                {empty.map((gap) => (
                  <div className="gap" key={gap.starts_at}>
                    <b>
                      {clock(gap.starts_at)}~{clock(gap.ends_at)}
                    </b>
                    <span>상생지원단 없음</span>
                  </div>
                ))}
                {editable ? (
                  <WriteButton
                    className="add-slot"
                    aria-label={`${title} 근무 추가`}
                    onClick={() => edit({ date })}
                  >
                    + 추가
                  </WriteButton>
                ) : (
                  !slots.length &&
                  !empty.length && <small>등록된 근무 없음</small>
                )}
              </div>
            </section>
          );
        })}
      </div>
      {!guest && selection && (
        <Editor
          selection={selection}
          dates={dates}
          people={roster.people}
          close={() => edit(undefined)}
          save={save}
        />
      )}
    </>
  );
}
