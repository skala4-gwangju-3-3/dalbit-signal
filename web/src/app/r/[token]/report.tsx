"use client";
import dynamic from "next/dynamic";
import { useCallback, useRef, useState } from "react";
import { useResource } from "@/lib/resource";
import { api, result, Problem } from "@/lib/api/client";
import { type S } from "@/lib/labels";
import { tooLong } from "@/lib/reason";
import { draft } from "@/lib/time";
import { clearDraft, clearThisDevice, readDraft, readMyReports, saveDraft, saveMyReport } from "@/lib/my-reports";
import { useLanguage } from "@/components/language";
import { Public } from "@/components/public";
import { Button, ErrorState, Wait, TextArea, isClosedZone } from "@/components/ui";
import { ReplyEmailField, type ReplyEmail } from "@/components/reply-email";
import { emailIssue, replyEmailBody } from "@/lib/reply-email";
import { notice as safetyNotice, safety, wordsNotice } from "./safety";
// 처음 화면에 필요 없는 세 화면(접수증·접수 중지·QR 없음)은 따로 받는다.
// 처음 내려받는 JS(성능 예산 150KB)를 줄이려는 것이고, 모두 사용자가 한 번 누르거나 응답을 받은 뒤에야 보인다.
const Closed = dynamic(() => import("./after").then((m) => m.Closed));
const NotFound = dynamic(() => import("./after").then((m) => m.NotFound));
const MyReports = dynamic(() => import("./after").then((m) => m.MyReports));
const Receipt = dynamic(() => import("./after").then((m) => m.Receipt));
export default function Report({
  token,
  initial,
}: {
  token: string;
  initial?: S["PublicConfig"];
}) {
  const q = useResource(
    useCallback(
      () =>
        result(
          api.GET("/api/v1/public/zones/{qr_token}", {
            params: { path: { qr_token: token } },
          }),
        ),
      [token],
    ),
  );
  return (
    <Public initial={initial} pending={safety()}>
      {(cfg, t) => (
        <>
          {/* 접수 중지 구역도 늦게 받는 묶음(Closed)을 기다리지 않고 112·119 안내를 바로 보인다. */}
          {(!q.data || !q.data.accepting) && wordsNotice(t)}
          {q.error instanceof Problem && q.error.status === 404 ? (
            <NotFound error={q.error} retry={() => q.refetch()} />
          ) : !q.data ? (
            <Wait q={q} />
          ) : !q.data.accepting ? (
            <Closed cfg={cfg} />
          ) : (
            <Form token={token} zone={q.data} cfg={cfg} />
          )}
        </>
      )}
    </Public>
  );
}
function Form({
  token,
  zone,
  cfg,
}: {
  token: string;
  zone: S["PublicZone"];
  cfg: S["PublicConfig"];
}) {
  const [value, set] = useState(() => readDraft(token));
  const [my, setMy] = useState(() => readMyReports());
  const [receipt, done] = useState<S["CreateReportResponse"]>();
  const [error, fail] = useState<unknown>();
  const [busy, sending] = useState(false);
  const lock = useRef(false);
  const [mail, setMail] = useState<ReplyEmail>({ email: "", consent: false, issue: "" });
  const { selector, t, language, date } = useLanguage(cfg.features.i18n);
  const notice = safetyNotice(language, t);
  const invalid = !value.text.trim()
    ? "내용을 써 주세요"
    : Array.from(value.text).length > cfg.text_max
      ? "too_long"
      : "";
  async function send() {
    if (lock.current) return;
    if (invalid) {
      fail(invalid === "too_long" ? tooLong(t, cfg.text_max) : t(invalid));
      return;
    }
    const mailIssue = emailIssue(mail.email, mail.consent);
    if (mailIssue) {
      setMail({ ...mail, issue: mailIssue });
      return;
    }
    lock.current = true;
    sending(true);
    fail(null);
    try {
      const r = await result(
        api.POST("/api/v1/public/reports", {
          params: { header: { "Idempotency-Key": value.key } },
          body: { qr_token: token, text: value.text, lang: language, ...replyEmailBody(mail.email, mail.consent) },
        }),
      );
      done(r);
      clearDraft(token);
      saveMyReport({
        code: r.public_code,
        token: r.status_token,
        zone: zone.zone_name,
      });
      void api
        .POST("/api/v1/public/reports/{public_code}/classify", {
          params: {
            path: { public_code: r.public_code },
            query: { t: r.status_token },
          },
          keepalive: true,
        })
        .catch(() => {});
    } catch (e) {
      fail(e);
      lock.current = false;
    } finally {
      sending(false);
    }
  }
  if (receipt)
    return (
      <Receipt receipt={receipt} zone={zone} notice={notice} t={t} date={date} />
    );
  return (
    <>
      <div className="row between">
        <strong>{zone.zone_name}</strong>
        {selector}
      </div>
      {notice}
      {my.length > 0 && <MyReports list={my} t={t} date={date} />}
      <form
        className="stack report-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <div>
          <h1>{t("무슨 일이 있나요?")}</h1>
          <small>{t("익명으로 생활 불편을 받아요. 24시간 안에 회신하는 것이 목표예요. 정식 답변이 필요하면 120에 내 주세요")}</small>
        </div>
        <TextArea
          suffix={t("자 남음")}
          label={t("민원 내용")}
          value={value.text}
          rows={4}
          readOnly={busy}
          placeholder={language === "ko" ? zone.example_texts?.[0] : undefined}
          onChange={(e) => {
            const next = draft(e.target.value, value);
            set(next);
            saveDraft(token, next);
            fail(null);
          }}
          hint={
            <>
              <span className="hint-sentence">
                {t("이름·연락처는 쓰지 않아도 됩니다.")}
              </span>
              <span className="hint-sentence">
                {t("전화번호 등은 자동으로 가립니다.")}
              </span>
              <span className="hint-sentence">
                {t("상생지원단이 이름을 발견하면 직접 가립니다.")}
              </span>
            </>
          }
          issue={
            error ? (
              typeof error === "string" ? (
                <p role="alert">{error}</p>
              ) : (
                <ErrorState error={error} />
              )
            ) : undefined
          }
        />
        {cfg.features.reply_email && (
          <ReplyEmailField value={mail} onChange={setMail} t={t} busy={busy} />
        )}
        {/* 접수가 중지된 구역은 다시 보내도 계속 409라서 보내기 단추를 거두고, 위의 112·119 안내를 따르게 한다. */}
        {!isClosedZone(error) && (
          <Button
            type="submit"
            className="primary big"
            busy={busy && t("접수 중")}
          >
            {t(error ? "다시 보내기" : "보내기")}
          </Button>
        )}
        <small className="privacy-note">
          {t(cfg.features.reply_email ? "이름·전화번호는 받지 않아요. 이메일은 적은 분만 받아 회신을 보내는 데만 쓰고, 최종 회신 7일 뒤 지웁니다. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 이메일은 AI에 보내지 않습니다. 민원 글 보관 기간은 아직 정하지 않았습니다." : "이름·연락처는 받지 않아요. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 민원 글 보관 기간은 아직 정하지 않았습니다.")}{" "}
          <a href="/about/data">{t("자세히 보기")}</a>
        </small>
      </form>
      {(value.text || my.length > 0) && (
        <button
          type="button"
          className="foot"
          onClick={() => {
            clearThisDevice(token);
            set({ text: "", key: "" });
            setMy([]);
          }}
        >
          {t("이 기기에서 지우기")}
        </button>
      )}
      <a className="foot" href="/about/data">
        {t("데이터 출처·개인정보 안내")}
      </a>
    </>
  );
}
