"use client";
import { useEffect, useState } from "react";
import { lang, keys, type S } from "@/lib/labels";
import { load, store, dateTime } from "@/lib/time";
export function useLanguage(enabled: boolean) {
  const [language, set] = useState<S["Lang"]>(() => {
    if (!enabled) return "ko";
    const selected = load<string>("dalbit.language", "");
    return (
      keys(lang).find((l) => l === selected) ??
      keys(lang).find((l) => navigator.language.startsWith(l)) ??
      "ko"
    );
  });
  const [words, setWords] = useState<Record<string, string>>({});
  useEffect(() => {
    document.documentElement.lang = language;
    let live = true;
    if (language !== "ko")
      import("@/lib/messages").then((m) => {
        if (live) setWords(m.translate(language));
      });
    return () => {
      live = false;
      document.documentElement.lang = "ko";
    };
  }, [language]);
  const t = (s: string) => (language === "ko" ? s : (words[s] ?? s));
  const selector = enabled && (
    <select
      aria-label="언어"
      value={language}
      onChange={(e) => {
        set(e.target.value as S["Lang"]);
        store("dalbit.language", e.target.value);
      }}
    >
      {keys(lang).map((l) => (
        <option key={l} value={l}>
          {lang[l]}
        </option>
      ))}
    </select>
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
