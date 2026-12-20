"use client";
import { Select } from "./ui/select";
import { useEffect, useState, useSyncExternalStore } from "react";
import { lang, keys } from "@/lib/lang";
import type { S } from "@/lib/labels";
import { load, store, dateTime } from "@/lib/time";
const CHANGED = "dalbit-language";
// 저장소가 막힌 브라우저에서도 이 탭에서 고른 언어를 오류·대기 문구에 넘긴다.
let chosen = "";
export const pick = (enabled: boolean): S["Lang"] => {
  if (!enabled) return "ko";
  const selected = load<string>("dalbit.language", "") || chosen;
  return (
    keys(lang).find((l) => l === selected) ??
    keys(lang).find((l) => navigator.language.startsWith(l)) ??
    "ko"
  );
};
export function rememberLanguage(v: S["Lang"]) {
  chosen = v;
  store("dalbit.language", v);
  dispatchEvent(new Event(CHANGED));
}
// 번역 사전은 한국어가 아닐 때만 늦게 받는다.
function useTranslate(language: S["Lang"]) {
  const [words, setWords] = useState<Record<string, string>>({});
  useEffect(() => {
    if (language === "ko") return;
    let live = true;
    import("@/lib/messages").then((m) => {
      if (live) setWords(m.translate(language));
    });
    return () => {
      live = false;
    };
  }, [language]);
  return (s: string) => (language === "ko" ? s : (words[s] ?? s));
}
// 언어 선택 화면 밖(오류·대기 안내)에서 같은 언어를 따라가게 한다.
export function useWords(enabled: boolean) {
  const language = useSyncExternalStore(
    (notify) => {
      addEventListener(CHANGED, notify);
      return () => removeEventListener(CHANGED, notify);
    },
    () => pick(enabled),
    () => "ko" as S["Lang"],
  );
  return useTranslate(language);
}
export function useLanguage(enabled: boolean) {
  const [language, set] = useState<S["Lang"]>(() => pick(enabled));
  const t = useTranslate(language);
  useEffect(() => {
    document.documentElement.lang = language;
    return () => {
      document.documentElement.lang = "ko";
    };
  }, [language]);
  const selector = enabled && (
    <Select
      label="언어"
      options={keys(lang)}
      labels={lang}
      value={language}
      onChange={(v) => {
        set(v);
        rememberLanguage(v);
      }}
    />
  );
  const date = (iso: string) =>
    language === "ko"
      ? dateTime(iso)
      : new Intl.DateTimeFormat(language, {
          timeZone: "Asia/Seoul",
          month: "short",
          day: "numeric",
          weekday: "short",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        }).format(new Date(iso)) + " KST";
  return { selector, t, language, date };
}
