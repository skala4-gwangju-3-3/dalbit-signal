"use client";
import { DeadEnd } from "@/app/s/dead-end";
import { useCallback, useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { useResource } from "@/lib/resource";
import { api, result, Problem } from "@/lib/api/client";
import { type S } from "@/lib/labels";
import { load, store, draft } from "@/lib/time";
import { askPermission, autoEnable, canAutoNotify } from "@/lib/push";
import { readMyReports, saveMyReport, statusHref } from "@/lib/my-reports";
import { useLanguage } from "@/components/language";
import { Public } from "@/components/public";
import { Button, ErrorState, Wait, TextArea, Card } from "@/components/ui";
import { ReplyEmailField, ReplyMailNotice, type ReplyEmail } from "@/components/reply-email";
import { emailIssue, replyEmailBody } from "@/lib/reply-email";
const Push = dynamic(() => import("@/components/push"), { ssr: false });
function safety(prefix = "위급하면", suffix = "에 먼저 전화하세요") {
  return (
    <p className="safety">
      {prefix}{" "}
      <span className="calls">
        <a href="tel:112">112</a> <a href="tel:119">119</a>
        {suffix}
      </span>
    </p>
  );
}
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
      {(cfg) => (
        <>
          {!q.data?.accepting && safety()}
          {q.error instanceof Problem && q.error.status === 404 ? (
            <DeadEnd error={q.error} retry={() => q.refetch()}>
              QR을 다시 찍어 주세요
            </DeadEnd>
          ) : !q.data ? (
            <Wait q={q} />
          ) : !q.data.accepting ? (
            <h1>지금은 이 구역에서 민원을 받지 않습니다</h1>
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
  const key = "dalbit.draft." + token;
  const [value, set] = useState(() => load(key, { text: "", key: "" }));
  const [my] = useState(() => readMyReports());
  const [pushShown, shown] = useState(true);
  const [receipt, done] = useState<S["CreateReportResponse"]>();
  const [error, fail] = useState<unknown>();
  const [busy, sending] = useState(false);
  const lock = useRef(false);
  const [canNotify, setCan] = useState<boolean>();
  const [notify, setNotify] = useState(true);
  const [auto, setAuto] = useState<"pending" | "on" | "fail">();
  useEffect(() => {
    let live = true;
    void canAutoNotify().then((v) => live && setCan(v));
    return () => {
      live = false;
    };
  }, []);
  const [copied, copy] = useState("");
  const [mail, setMail] = useState<ReplyEmail>({ email: "", consent: false, issue: "" });
  const { selector, t, language, date } = useLanguage(cfg.features.i18n);
  const notice =
    language === "ko"
      ? safety()
      : safety(t("위급하면"), `\u00a0${t("먼저 신고하세요")}`);
  const invalid = !value.text.trim()
    ? "내용을 써 주세요"
    : Array.from(value.text).length > cfg.text_max
      ? "500자 안으로 써 주세요"
      : "";
  async function send() {
    if (lock.current) return;
    if (invalid) {
      fail(t(invalid));
      return;
    }
    const mailIssue = emailIssue(mail.email, mail.consent);
    if (mailIssue) {
      setMail({ ...mail, issue: mailIssue });
      return;
    }
    lock.current = true;
    // 사용자 동작 안에서, 어떤 await보다도 먼저 권한을 묻는다. 접수는 이 답을 기다리지 않는다.
    const permission = notify && canNotify ? askPermission() : undefined;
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
      if (permission) {
        setAuto("pending");
        void autoEnable(
          { code: r.public_code, token: r.status_token },
          permission,
        ).then(setAuto);
      }
      store(key);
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
      <>
        {receipt.emergency_notice ? (
          <Card role="alert" className="red">
            <h2>{t("사람이 다쳤거나 위험하면 지금 112·119에 전화하세요")}</h2>
            {notice}
          </Card>
        ) : notice}
        <Card className="ticket">
          <h1>
            {t("접수증")} · {zone.zone_name}
          </h1>
          <strong
            className="receipt-code"
            tabIndex={-1}
            ref={(el) => {
              el?.focus();
            }}
          >
            {receipt.public_code}
          </strong>
          <p>
            <time dateTime={receipt.reply_due_at}>
              {date(receipt.reply_due_at)}
            </time>
            {t("까지 회신을 드립니다")}
          </p>
          {receipt.reply_mail && <ReplyMailNotice t={t} />}
          {auto === "pending" && (
            <p className="reply-line" role="status">
              {t("화면 위 알림 허용을 눌러 주세요")}
            </p>
          )}
          {auto === "on" ? (
            <p className="reply-line">
              {t("회신이 오면 이 폰에 알림이 와요. 창을 닫아도 돼요")}
            </p>
          ) : (
            <>
              <h2>
                {t(
                  receipt.reply_mail
                    ? "회신은 메일과 이 폰으로 받아요"
                    : "회신은 이 폰으로 받아요",
                )}
              </h2>
              <ol className="reply-steps">
                {pushShown && (
                  <li>
                    {t(
                      "[회신 오면 알림 받기]를 켜면 처리반 회신이 도착할 때 폰 알림이 와요",
                    )}
                  </li>
                )}
                <li>
                  {t(
                    "이 폰에 내 민원이 저장돼요. QR을 다시 찍거나 이 주소로 오면 바로 볼 수 있어요",
                  )}
                </li>
                <li>{t("다른 폰에서 보려면 주소를 복사해 두세요")}</li>
              </ol>
              {auto !== "pending" && (
                <Push
                  primary
                  onSettle={shown}
                  target={{
                    code: receipt.public_code,
                    token: receipt.status_token,
                  }}
                  t={t}
                />
              )}
            </>
          )}
          <a
            className={auto === "on" || pushShown ? "btn" : "btn primary"}
            href={receipt.status_path}
          >
            {t("내 민원 보기")}
          </a>
          <Button
            onClick={async () => {
              const url = location.origin + receipt.status_path;
              try {
                await navigator.clipboard.writeText(url);
                copy(t("주소를 복사했습니다"));
              } catch {
                copy(url);
              }
            }}
          >
            {t("주소 복사")}
          </Button>
          <span role="status">{copied}</span>
        </Card>
      </>
    );
  return (
    <>
      <div className="row between">
        <strong>{zone.zone_name}</strong>
        {selector}
      </div>
      {notice}
      <MyReports list={my} t={t} date={date} />
      <form
        className="stack"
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
            store(key, next);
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
                {t("처리반이 이름을 발견하면 직접 가립니다.")}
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
        {canNotify === true && (
          <label className="notify-check">
            <input
              type="checkbox"
              checked={notify}
              disabled={busy}
              onChange={(e) => setNotify(e.target.checked)}
            />
            <span>{t("회신 오면 이 폰으로 알림 받기")}</span>
          </label>
        )}
        <Button
          type="submit"
          className="primary big"
          busy={busy && t("접수 중")}
        >
          {t(error ? "다시 보내기" : "보내기")}
        </Button>
        {canNotify === false && (
          <p className="notify-note">
            {t("이 폰에서는 알림 대신, 같은 QR을 다시 찍으면 회신이 바로 보여요")}
          </p>
        )}
        <small className="privacy-note">
          {t(cfg.features.reply_email ? "이름·전화번호는 받지 않아요. 이메일은 적은 분만 받아 회신을 보내는 데만 쓰고, 최종 회신 7일 뒤 지웁니다. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 이메일은 AI에 보내지 않습니다. 민원 글 보관 기간은 아직 정하지 않았습니다." : "이름·연락처는 받지 않아요. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 민원 글 보관 기간은 아직 정하지 않았습니다.")}{" "}
          <a href="/about/data">{t("자세히 보기")}</a>
        </small>
      </form>
      <a className="foot" href="/about/data">
        {t("데이터 출처·개인정보 안내")}
      </a>
    </>
  );
}

function MyReports({
  list,
  t,
  date,
}: {
  list: ReturnType<typeof readMyReports>;
  t: (s: string) => string;
  date: (iso: string) => string;
}) {
  if (list.length === 0) return null;
  const head = `${t("이 폰에서 넣은 민원")} ${list.length}${t("건")} — ${t("회신 확인하기")}`;
  if (list.length === 1)
    return (
      <a className="btn" href={statusHref(list[0])}>
        {head}
      </a>
    );
  return (
    <details>
      <summary>{head}</summary>
      <ul className="stack">
        {list.map((r, i) => (
          <li key={r.code}>
            <a className={i === 0 ? "btn primary" : "btn"} href={statusHref(r)}>
              {r.code} · {r.zone} · {date(new Date(r.at).toISOString())}
            </a>
          </li>
        ))}
      </ul>
    </details>
  );
}
