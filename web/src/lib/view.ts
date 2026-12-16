import { useSyncExternalStore } from "react";
import type { S } from "./labels";

// Reflect controlled inputs synchronously; browser history restores the same snapshot.
function subscribe(notify: () => void) {
  window.addEventListener("popstate", notify);
  window.addEventListener("dalbit:view", notify);
  return () => {
    window.removeEventListener("popstate", notify);
    window.removeEventListener("dalbit:view", notify);
  };
}
const search = () => location.search;

// Only non-sensitive view state belongs in the URL. Keep filters when opening a report.
export function updateView(
  values: Record<string, string | undefined>,
  push = false,
) {
  const url = new URL(location.href);
  for (const [key, value] of Object.entries(values)) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  if (push) history.pushState({ reportOverlay: true }, "", url);
  else history.replaceState(null, "", url);
  window.dispatchEvent(new Event("dalbit:view"));
}
export function useView(me: S["Me"]) {
  const query = new URLSearchParams(
    useSyncExternalStore(subscribe, search, () => ""),
  );
  const area =
    me.area_ids.find((a) => a === query.get("area")) ?? me.area_ids[0];
  const report = query.get("report") ?? "";
  const id = /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(report)
    ? report
    : "";
  function inspect(next: string) {
    if (!next && history.state?.reportOverlay) history.back();
    else updateView({ report: next }, !id && !!next);
  }
  return { query, area, id, inspect };
}
