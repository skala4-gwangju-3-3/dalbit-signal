"use client";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { notice } from "./safety";
import { DeadEnd } from "@/app/s/dead-end";
import { Button, Card } from "@/components/ui";
import { ReplyMailNotice } from "@/components/reply-email";
import { useLanguage } from "@/components/language";
import type { Problem } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { statusHref, type readMyReports } from "@/lib/my-reports";

// report.tsx가 next/dynamic으로 늦게 받는 화면들. 첫 화면 JS 예산(scripts/analyze.mjs)을 지키려고 나눴다.
export function Closed({ cfg }: { cfg: S["PublicConfig"] }) {
  const { selector, t, language } = useLanguage(cfg.features.i18n);
  return (
    <div className="stack">
      {notice(language, t)}
      <div className="row between">
        <h1>{t("지금은 이 구역에서 민원을 받지 않습니다")}</h1>
        {selector}
      </div>
      <Link className="btn primary" href="/">
        {t("처음 화면으로")}
      </Link>
    </div>
  );
}

export function NotFound({ error, retry }: { error: Problem; retry: () => void }) {
  return (
    <DeadEnd error={error} retry={retry}>
      QR을 다시 찍어 주세요
    </DeadEnd>
  );
}

// 렌더마다 새 함수를 주면 다시 그릴 때(주소 복사) 포커스가 접수번호로 되돌아간다. 한 번만 맞춘다.
const focusOnce = (el: HTMLElement | null) => el?.focus();
export function Receipt({
  receipt,
  zone,
  notice,
  t,
  date,
}: {
  receipt: S["CreateReportResponse"];
  zone: S["PublicZone"];
  notice: ReactNode;
  t: (s: string) => string;
  date: (iso: string) => string;
}) {
  const [copied, copy] = useState("");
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
          <strong className="receipt-code" tabIndex={-1} ref={focusOnce}>
            {receipt.public_code}
          </strong>
          <p>
            <time dateTime={receipt.reply_due_at}>
              {date(receipt.reply_due_at)}
            </time>
            {t("까지 회신을 드립니다")}
          </p>
          {receipt.reply_mail && <ReplyMailNotice t={t} />}
          <h2>
            {t(
              receipt.reply_mail
                ? "회신은 메일과 내 민원 화면으로 받아요"
                : "회신은 내 민원 화면으로 받아요",
            )}
          </h2>
          <ol className="reply-steps">
            <li>
              {t(
                "이 폰에 내 민원이 저장돼요. QR을 다시 찍거나 이 주소로 오면 바로 볼 수 있어요",
              )}
            </li>
            <li>{t("다른 폰에서 보려면 주소를 복사해 두세요")}</li>
          </ol>
          <a
            className="btn primary"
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
}

export function MyReports({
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
