"use client";
import { DeadEnd } from "@/app/s/dead-end";
import { useCallback, useRef, useState } from "react";
import { useResource } from "@/lib/resource";
import { api, result, Problem } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { useLanguage } from "@/components/language";
import { duration, remaining, stamp } from "@/lib/time";
import { clockSkew, receiptPoll, withClock } from "@/lib/receipt-poll";
import { Public } from "@/components/public";
import { Banner, Button, ErrorState, Wait, Card } from "@/components/ui";
import { StepBar, Timeline } from "@/components/ui/data-parts";
const poll = (p: S["PublicReportStatus"]) => receiptPoll(p);
// 내 민원에서 나갈 길. 번역 사전(messages.ts)을 건드리지 않게 이 화면에만 둔다.
const home = { ko: "처음 화면", en: "Home", zh: "首页", ja: "ホーム" } satisfies Record<S["Lang"], string>;
export default function Status({
  code,
  token,
  initial,
}: {
  code: string;
  token: string;
  initial?: S["PublicConfig"];
}) {
  const last = useRef<{
    tag: string;
    skew: number;
    report: S["PublicReportStatus"];
  } | null>(
    null,
  );
  const q = useResource(
    useCallback(async () => {
      const res = await api.GET("/api/v1/public/reports/{public_code}", {
        params: {
          path: { public_code: code },
          query: { t: token },
          header: last.current ? { "If-None-Match": last.current.tag } : {},
        },
      });
      if (res.response.status === 304 && last.current)
        return withClock(last.current.report, last.current.skew);
      if (!res.data) throw new Problem(res.response.status, res.error);
      const tag = res.response.headers.get("ETag");
      if (tag)
        last.current = { tag, skew: clockSkew(res.data.server_time), report: res.data };
      return res.data;
    }, [code, token]),
    poll,
  );
  return (
    <Public initial={initial}>
      {(cfg) =>
        q.error instanceof Problem && q.error.status === 404 ? (
          <DeadEnd heading error={q.error}>민원을 찾을 수 없습니다</DeadEnd>
        ) : !q.data ? (
          <>
            <Wait q={q} />
            {/* 조회가 실패했을 때도 '다시 시도'만 남지 않게 돌아갈 길을 둔다. */}
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            {q.error != null && <a className="foot" href="/">← 처음 화면</a>}
          </>
        ) : (
          <>
            {q.error && <Wait q={q} />}
            <Receipt p={q.data} token={token} enabled={cfg.features.i18n} />
          </>
        )
      }
    </Public>
  );
}
function Receipt({
  p,
  token,
  enabled,
}: {
  p: S["PublicReportStatus"];
  token: string;
  enabled: boolean;
}) {
  const { t, selector, date, language } = useLanguage(enabled);
  const at = stamp(language, p.server_time);
  const params = { path: { public_code: p.public_code }, query: { t: token } };
  const seconds =
    (Date.parse(p.reply_due_at) - Date.parse(p.server_time)) / 1000 -
    (p.demo_shift_min ?? 0) * 60;
  // 번역 낱말에는 '일'이 없다. 다른 언어에서는 "1일 남음"이 한국어로 남지 않게 시간·분으로만 적는다.
  const left =
    language === "ko"
      ? remaining(seconds)
      : `${duration(Math.ceil(Math.abs(seconds) / 60))} ${seconds < 0 ? "지남" : "남음"}`.replace(
          /시간|분 남음|분 지남/g,
          t,
        );
  const [rated, mark] = useState(false);
  const [busy, set] = useState(false);
  const [error, fail] = useState<unknown>();
  async function rate(score: number) {
    set(true);
    try {
      await result(
        api.POST("/api/v1/public/reports/{public_code}/feedback", {
          params,
          body: { score },
        }),
      );
      mark(true);
    } catch (e) {
      fail(e);
    } finally {
      set(false);
    }
  }
  return (
    <>
      {p.is_demo_case && (
        <small>
          {t("가상 민원")}
          {p.demo_shift_min
            ? ` · ${t("시간 이동")} +${Math.floor(p.demo_shift_min / 60)}${t("시간")}`
            : ""}
        </small>
      )}
      <div className="row between">
        <h1>{t("내 민원")}</h1>
        {selector}
      </div>
      <small className="meta-parts">
        <span>{p.zone_name}</span>
        <span className="unit">{p.public_code}</span>
      </small>
      <StepBar report={p} t={t} at={at} />
      {p.status !== "replied" && p.status !== "hidden" && (
        <>
          <small>
            {t("회신이 오면 이 화면에 보여 드려요")}
          </small>
        </>
      )}
      {p.status === "escalated" ? (
        <Banner>
          {t("24시간 안에 회신하지 못해 지자체 이관 목록에 올렸어요.")}
          <br />
          {t("지자체 이관 뒤에도 상생지원단 회신이 오면 이 화면에 보여요.")}
        </Banner>
      ) : p.status === "hidden" ? (
        <Banner>
          {t("이 민원은 운영 기준에 따라 처리하지 않기로 했습니다.")}
        </Banner>
      ) : (
        p.status !== "replied" && (
          <Card>
            <h2>{t("회신 기한")}</h2>
            <p className="meta-parts">
              <span className="unit">{date(p.reply_due_at)}{t("까지")}</span>{" "}
              <span className="unit">{left}</span>
            </p>
          </Card>
        )
      )}
      <div aria-live="polite">
        {p.reply && (
          <Card>
            <h2>
              {t(p.reply.kind === "progress" ? "진행 안내" : "회신이 왔습니다")}
            </h2>
            <p className="reply" lang={p.reply.lang}>
              {p.reply.text}
            </p>
            {p.reply.text_ko && <p>{p.reply.text_ko}</p>}
            <small>{date(p.reply.approved_at)}</small>
            {rated || p.feedback_score ? (
              <strong>{t("고맙습니다")}</strong>
            ) : (
              p.feedback_allowed && (
                <>
                  <p>{t("도움이 되었나요?")}</p>
                  <div className="row">
                    {[1, 2, 3, 4, 5].map((n) => (
                      <Button key={n} disabled={busy} onClick={() => rate(n)}>
                        {n}
                        {t("점")}
                      </Button>
                    ))}
                  </div>
                  {error != null && <ErrorState error={error} />}
                </>
              )
            )}
          </Card>
        )}
      </div>
      <h2>{t("처리 기록")}</h2>
      <Timeline items={p.timeline} t={t} at={at} />
      {/* / serves a standalone HTML document, not an App Router page. */}
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
      <a className="foot" href="/">← {home[language]}</a>
    </>
  );
}
