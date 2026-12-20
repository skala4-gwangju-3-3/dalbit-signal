"use client";
import { useSyncExternalStore } from "react";
import { Problem } from "@/lib/api/client";
import { Button } from "@/components/ui";

type L = "ko" | "en" | "zh" | "ja";
// 번역 사전(messages.ts)을 건드리지 않게 이 화면에만 둔다. 모르는 문구는 받은 그대로 보인다.
const words: Record<L, { retry: string; home: string; ask: string; known: Record<string, string> }> = {
  ko: { retry: "다시 시도", home: "← 처음 화면으로", ask: "문의 시 알려 주세요", known: {} },
  en: {
    retry: "Try again",
    home: "← Back to home",
    ask: "Please tell us this when you contact us",
    known: { "QR을 다시 찍어 주세요": "Please scan the QR code again", "민원을 찾을 수 없습니다": "We could not find this complaint" },
  },
  zh: {
    retry: "重试",
    home: "← 返回首页",
    ask: "咨询时请告知此编号",
    known: { "QR을 다시 찍어 주세요": "请重新扫描二维码", "민원을 찾을 수 없습니다": "找不到该投诉" },
  },
  ja: {
    retry: "再試行",
    home: "← ホームへ戻る",
    ask: "お問い合わせの際はこの番号をお伝えください",
    known: { "QR을 다시 찍어 주세요": "QRをもう一度読み取ってください", "민원을 찾을 수 없습니다": "相談が見つかりません" },
  },
};

// 접수·내 민원 화면의 언어 선택(dalbit.language)이나 브라우저 언어를 따른다.
const ALL: L[] = ["ko", "en", "zh", "ja"];
function currentLanguage(): L {
  let saved = "";
  try {
    saved = JSON.parse(localStorage.getItem("dalbit.language") ?? '""');
  } catch {}
  return ALL.find((l) => l === saved) ?? ALL.find((l) => navigator.language.startsWith(l)) ?? "ko";
}
const never = () => () => {};

// 막다른 길이 되지 않게: 오류 안내 + 처음 화면 링크. 문의 번호는 작은 회색 글씨로만.
export function DeadEnd({
  error,
  children,
  retry,
  heading,
}: {
  error: unknown;
  children: string;
  retry?: () => void;
  // 이 안내가 화면의 유일한 본문이면(/s/<코드> 못 찾음) 페이지 제목(h1)으로 만든다.
  heading?: boolean;
}) {
  const w = words[useSyncExternalStore(never, currentLanguage, () => "ko" as L)];
  const id = error instanceof Problem ? error.info?.request_id : undefined;
  return (
    <div className="stack">
      <div role="alert" className="problem stack">
        {heading ? (
          <h1>{w.known[children] ?? children}</h1>
        ) : (
          <strong>{w.known[children] ?? children}</strong>
        )}
        {retry && <Button onClick={retry}>{w.retry}</Button>}
      </div>
      {/* / serves a standalone HTML document, not an App Router page. */}
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
      <a className="foot" href="/">{w.home}</a>
      {id && <small style={{ color: "var(--muted)" }}>{w.ask}: {id}</small>}
    </div>
  );
}
