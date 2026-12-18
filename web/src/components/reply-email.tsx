"use client";
import { Fragment, useId } from "react";
import { BAD_EMAIL, NEED_CONSENT, mailStatus } from "@/lib/reply-email";

// 이메일은 개인정보라 localStorage 초안에 넣지 않는다(화면 메모리에만).
export type ReplyEmail = { email: string; consent: boolean; issue: string };
type T = (s: string) => string;
// 문장마다 한 줄(접수 칸 도움말과 같은 hint-sentence)로 끊어 낱말 중간 줄바꿈을 줄인다.
const HELP = [
  "적어 두면 처리 현황과 회신을 메일로 보내 드려요.",
  "알림을 켜지 않아도, 이 화면을 닫아도 받을 수 있어요.",
];
const CONSENT = [
  "받는 것: 이메일 · 쓰는 곳: 처리 현황과 회신 보내기",
  "지우는 때: 최종 회신 7일 뒤(회신이 없어도 접수 30일 뒤)",
  "동의하지 않아도 민원은 접수돼요.",
];
const RECEIPT = [
  "적어 주신 이메일로 접수 확인 메일이 가요.",
  "진행 안내와 회신도 같은 주소로 보내 드려요.",
  "메일이 안 보이면 스팸함을 확인해 주세요.",
];
const Lines = ({ t, lines }: { t: T; lines: string[] }) =>
  lines.map((s) => (
    <span key={s} className="hint-sentence">
      {t(s)}
    </span>
  ));

export function ReplyEmailField({
  value,
  onChange,
  t,
  busy,
}: {
  value: ReplyEmail;
  onChange: (v: ReplyEmail) => void;
  t: T;
  busy?: boolean;
}) {
  const id = useId();
  const set = (patch: Partial<ReplyEmail>) =>
    onChange({ ...value, ...patch, issue: "" });
  const describe = (own: string, issue: string) =>
    own + (value.issue === issue ? ` ${id}err` : "");
  return (
    <div className="field reply-email">
      <label htmlFor={id}>{t("회신 받을 이메일 (선택)")}</label>
      <input
        id={id}
        type="text"
        inputMode="email"
        autoComplete="email"
        autoCapitalize="none"
        spellCheck={false}
        maxLength={254}
        value={value.email}
        readOnly={busy}
        aria-invalid={value.issue === BAD_EMAIL}
        aria-describedby={describe(id + "help", BAD_EMAIL)}
        onChange={(e) => set({ email: e.target.value })}
      />
      <small id={id + "help"}>
        <Lines t={t} lines={HELP} />
      </small>
      {value.email.trim() !== "" && (
        <>
          <label>
            <input
              type="checkbox"
              checked={value.consent}
              disabled={busy}
              aria-invalid={value.issue === NEED_CONSENT}
              aria-describedby={describe(id + "consent", NEED_CONSENT)}
              onChange={(e) => set({ consent: e.target.checked })}
            />
            {t("회신을 보내는 데 이메일을 쓰는 것에 동의해요")}
          </label>
          <small id={id + "consent"}>
            <Lines t={t} lines={CONSENT} />
          </small>
        </>
      )}
      {value.issue && (
        <p role="alert" id={id + "err"} className="problem">
          {t(value.issue)}
        </p>
      )}
    </div>
  );
}

export function ReplyMailNotice({ t }: { t: T }) {
  return (
    <div className="reply-mail">
      <h2>{t("처리 현황을 메일로 보내 드려요")}</h2>
      <p>
        <Lines t={t} lines={RECEIPT} />
      </p>
    </div>
  );
}

// 직원 상세의 '민원인에게 회신' 영역 두 줄(주소는 서버가 주지 않는다).
export function ReplyMailStatus({ mail }: { mail: Parameters<typeof mailStatus>[0] }) {
  return (
    <p>
      {mailStatus(mail).map((s, i) => (
        <Fragment key={s}>
          {i > 0 && " · "}
          <span className="unit">{i ? s : <strong>{s}</strong>}</span>
        </Fragment>
      ))}
      <br />
      <small>승인하면 민원인 메일로도 갑니다</small>
    </p>
  );
}
