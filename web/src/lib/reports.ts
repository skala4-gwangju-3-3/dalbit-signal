import type { S } from "./labels";

const limit = 200;
const isOpen = (status: S["ReportStatus"]) =>
  ["received", "assigned", "acked"].includes(status);
export const isActive = (status: S["ReportStatus"]) =>
  isOpen(status) || status === "resolved";

// 서버 목록은 최신 200건까지만 준다. counts.all이 받은 건수보다 크면 화면의 건수는 일부 기준이다.
export const reportLimit = limit;
export function truncation(list: S["ReportList"] | undefined) {
  return list && list.counts.all > list.items.length
    ? { shown: list.items.length, total: list.counts.all }
    : null;
}

export function nextStep(status: S["ReportStatus"]) {
  if (status === "acked") return "action";
  if (status === "resolved") return "reply";
  if (isOpen(status)) return "ack";
  return null;
}

function remaining(row: S["ReportCore"]) {
  const step = nextStep(row.status);
  return step && row.deadlines[step].state !== "done"
    ? row.deadlines[step].remaining_s
    : Infinity;
}

export function queues(
  rows: S["ReportCore"][],
  zone: string,
  category: string,
) {
  const all = rows.filter(
    (r) =>
      (!zone || zone === r.zone_id) &&
      (category === "all" || category === r.category),
  );
  return {
    pending: all
      .filter((r) => isActive(r.status))
      .sort(
        (a, b) =>
          Number(b.urgency === "urgent") - Number(a.urgency === "urgent") ||
          remaining(a) - remaining(b) ||
          Date.parse(b.created_at) - Date.parse(a.created_at),
      ),
    escalated: all.filter((r) => r.status === "escalated"),
    replied: all.filter((r) => r.status === "replied"),
    all,
  };
}

function inTab(row: S["ReportCore"], tab: S["ReportTab"]) {
  switch (tab) {
    case "review":
      return row.needs_review && isActive(row.status);
    case "open":
      return isOpen(row.status);
    case "awaiting_reply":
      return row.status === "resolved";
    case "done":
      return ["replied", "escalated"].includes(row.status);
    case "all":
      return true;
  }
}

export function merge(
  prev: S["ReportList"] | undefined,
  fresh: S["ReportList"],
  tab?: S["ReportTab"],
): S["ReportList"] {
  const elapsed = prev
    ? Math.max(
        0,
        Math.round(
          (Date.parse(fresh.server_time) - Date.parse(prev.server_time)) / 1000,
        ),
      )
    : 0;
  const map = new Map(prev?.items.map((x) => [x.id, x]));
  // The delta API omits unchanged rows. Age only those deadlines using the server clock.
  if (elapsed)
    for (const [id, item] of map) {
      const deadlines = { ...item.deadlines };
      for (const key of ["ack", "action", "reply"] as const) {
        const d = deadlines[key];
        if (d.state === "done") continue;
        const remaining_s = d.remaining_s - elapsed;
        const warn =
          (Date.parse(d.due_at) - Date.parse(item.created_at)) / 5000;
        deadlines[key] = {
          ...d,
          remaining_s,
          state:
            remaining_s < 0 ? "overdue" : remaining_s < warn ? "warn" : "ok",
        };
      }
      // v_report_state can change effective_status without touching updated_at.
      const expired =
        isActive(item.status) &&
        !deadlines.reply.done_at &&
        deadlines.reply.state === "overdue";
      map.set(id, {
        ...item,
        deadlines,
        status: expired ? "escalated" : item.status,
      });
    }
  fresh.items.forEach((x) => map.set(x.id, x));
  fresh.removed_ids.forEach((id) => map.delete(id));
  const items = Array.from(map.values());
  const filtered = tab ? items.filter((row) => inTab(row, tab)) : items;
  return {
    ...fresh,
    items: filtered.sort(
      (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
    ),
  };
}

export type ReportFilter = {
  tab?: S["ReportTab"];
  zone?: string;
  status?: S["ReportStatus"][];
  include_synthetic?: boolean;
};

export async function loadReports(
  prev: S["ReportList"] | undefined,
  filter: ReportFilter,
  read: (
    query: ReportFilter & { since?: string; limit: number },
  ) => Promise<S["ReportList"]>,
) {
  const { tab } = filter;
  const full = { ...filter, limit };
  const fresh = await read(
    prev ? { ...full, tab: "all", since: prev.server_time } : full,
  );
  const merged = merge(prev, fresh, tab);
  // Counts ignore zone/status. A scope change can omit a row even from removed_ids.
  if (tab && !filter.zone && !filter.status?.length) {
    const count = merged.counts[tab];
    if (count <= limit && count !== merged.items.length)
      return merge(undefined, await read(full), tab);
  }
  return merged;
}
