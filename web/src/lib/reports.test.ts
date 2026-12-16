import { readFileSync } from "node:fs";
import { expect, test, vi } from "vitest";
import type { S } from "./labels";
import { loadReports, merge } from "./reports";

function list(): S["ReportList"] {
  const data: S["ReportList"] = JSON.parse(
    readFileSync("../contracts/mock/reports_list.json", "utf8"),
  );
  const row = data.items[0];
  row.status = "resolved";
  row.deadlines.reply.remaining_s = 1;
  data.server_time = new Date(
    Date.parse(row.deadlines.reply.due_at) - 1000,
  ).toISOString();
  data.items = [row];
  data.counts = { awaiting_reply: 1, open: 0, review: 0, done: 0, all: 1 };
  return data;
}

function delta(prev: S["ReportList"], seconds: number): S["ReportList"] {
  return {
    ...prev,
    items: [],
    server_time: new Date(
      Date.parse(prev.server_time) + seconds * 1000,
    ).toISOString(),
  };
}

test.each(["received", "assigned", "acked", "resolved"] as const)(
  "%s: 변경 행 없이 회신 기한을 넘긴 경우에만 자치구로 인계한다",
  (status) => {
    const prev = list();
    prev.items[0].status = status;
    const atDue = merge(prev, delta(prev, 1));
    expect(atDue.items[0].status).toBe(status);
    const after = merge(atDue, delta(atDue, 1));
    expect(after.items[0].status).toBe("escalated");
    expect(after.items[0].deadlines.reply.state).toBe("overdue");
    expect(prev.items[0].deadlines.reply.remaining_s).toBe(1);
  },
);

test("이미 회신했거나 새 응답이 도착한 행은 기한으로 덮어쓰지 않는다", () => {
  const prev = list();
  const fresh = delta(prev, 2);
  const row = prev.items[0];
  fresh.items = [{ ...row, status: "replied" }];
  expect(merge(prev, fresh).items[0].status).toBe("replied");
  row.deadlines.reply.done_at = prev.server_time;
  row.deadlines.reply.state = "done";
  expect(merge(prev, delta(prev, 2)).items[0].status).toBe("resolved");
});

test("기한 경과로 회신 대기가 0건이면 거른 뒤 재조회하지 않는다", async () => {
  const prev = list();
  const fresh = delta(prev, 2);
  fresh.counts = { ...prev.counts, awaiting_reply: 0, done: 1 };
  const read = vi.fn().mockResolvedValue(fresh);
  const result = await loadReports(prev, { tab: "awaiting_reply" }, read);
  expect(result.items).toEqual([]);
  expect(read).toHaveBeenCalledTimes(1);
});

test.each(["awaiting_reply", "all"] as const)(
  "%s: 범위에서 사라진 행은 since 없는 전체 응답으로 교체하고 또 어긋나도 멈춘다",
  async (tab) => {
    const prev = list();
    const fresh = delta(prev, 1);
    fresh.counts = { ...prev.counts, awaiting_reply: 0, all: 0 };
    const full = delta(fresh, 1);
    full.counts = prev.counts;
    const read = vi
      .fn()
      .mockResolvedValueOnce(fresh)
      .mockResolvedValueOnce(full);
    const result = await loadReports(prev, { tab }, read);
    expect(read.mock.calls).toEqual([
      [{ tab: "all", since: prev.server_time, limit: 200 }],
      [{ tab, limit: 200 }],
    ]);
    expect(result).toEqual(full);
  },
);

test("끝남 탭은 변경 목록에 없는 기한 초과 행도 전체 조회로 복구한다", async () => {
  const prev = list();
  const expired = { ...prev.items[0], status: "escalated" as const };
  prev.items = [];
  const fresh = delta(prev, 2);
  fresh.counts = { ...prev.counts, done: 1, awaiting_reply: 0 };
  const read = vi
    .fn()
    .mockResolvedValueOnce(fresh)
    .mockResolvedValueOnce({ ...fresh, items: [expired] });
  const result = await loadReports(prev, { tab: "done" }, read);
  expect(read.mock.calls[1]).toEqual([{ tab: "done", limit: 200 }]);
  expect(result.items).toEqual([expired]);
});

test.each([200, 201])(
  "끝남 %i건: 200건 이하만 누락을 복구한다",
  async (done) => {
    const prev = list();
    prev.items = [];
    const fresh = delta(prev, 1);
    fresh.counts = { ...prev.counts, done, all: done, awaiting_reply: 0 };
    const read = vi.fn().mockResolvedValue(fresh);
    await loadReports(prev, { tab: "done" }, read);
    expect(read).toHaveBeenCalledTimes(done === 200 ? 2 : 1);
  },
);
