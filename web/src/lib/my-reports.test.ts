import { beforeEach, describe, expect, it, vi } from "vitest";

const data = new Map<string, string>();
const storage = {
  getItem: (k: string) => data.get(k) ?? null,
  setItem: (k: string, v: string) => void data.set(k, v),
  removeItem: (k: string) => void data.delete(k),
  clear: () => data.clear(),
  get length() {
    return data.size;
  },
  key: (i: number) => [...data.keys()][i] ?? null,
};
vi.stubGlobal("localStorage", storage);
import {
  clearThisDevice,
  DRAFT_TTL_MS,
  MY_REPORTS_KEY,
  MY_REPORTS_TTL_MS,
  readDraft,
  readMyReports,
  saveDraft,
  saveMyReport,
  statusHref,
} from "./my-reports";

const DAY = 24 * 60 * 60 * 1000;
const item = (n: number) => ({ code: `D-${n}`, token: `tok${n}`, zone: "골목" });

describe("my-reports", () => {
  beforeEach(() => localStorage.clear());

  it("저장하면 최근 순으로 읽는다", () => {
    saveMyReport(item(1), 1000);
    saveMyReport(item(2), 2000);
    expect(readMyReports(3000).map((r) => r.code)).toEqual(["D-2", "D-1"]);
    expect(readMyReports(3000)[0]).toMatchObject({ token: "tok2", zone: "골목", at: 2000 });
  });
  it("같은 접수번호는 하나만 남긴다", () => {
    saveMyReport(item(1), 1000);
    saveMyReport(item(1), 2000);
    expect(readMyReports(3000)).toHaveLength(1);
  });
  it("expires stale entries: 토큰은 7일", () => {
    expect(MY_REPORTS_TTL_MS).toBe(7 * DAY);
    saveMyReport(item(1), 0);
    expect(readMyReports(7 * DAY - 1)).toHaveLength(1);
    expect(readMyReports(7 * DAY + 1)).toHaveLength(0);
    // 만료된 토큰은 읽기만 해도 저장소에서 지운다
    expect(localStorage.getItem(MY_REPORTS_KEY)).toBeNull();
  });
  it("drops draft after 24h", () => {
    expect(DRAFT_TTL_MS).toBe(DAY);
    saveDraft("tk", { text: "가게 앞 소음", key: "k1" }, 0);
    expect(readDraft("tk", DAY - 1)).toMatchObject({ text: "가게 앞 소음", key: "k1" });
    expect(readDraft("tk", DAY + 1)).toEqual({ text: "", key: "" });
    expect(localStorage.getItem("dalbit.draft.tk")).toBeNull();
  });
  it("옛 형식(시각 없음) 초안은 버린다", () => {
    localStorage.setItem("dalbit.draft.tk", JSON.stringify({ text: "x", key: "k" }));
    expect(readDraft("tk")).toEqual({ text: "", key: "" });
  });
  it("이 기기에서 지우기는 모든 구역의 초안과 내 민원을 지운다", () => {
    saveDraft("tk", { text: "a", key: "k" });
    saveDraft("other", { text: "b", key: "k" });
    saveMyReport(item(1));
    clearThisDevice("tk");
    expect(readDraft("tk").text).toBe("");
    expect(readMyReports()).toEqual([]);
    expect(readDraft("other").text).toBe("");
  });
  it("30일이 지나면 버린다", () => {
    const t = 10 * DAY;
    saveMyReport(item(1), t);
    saveMyReport(item(2), t + 20 * DAY);
    const now = t + MY_REPORTS_TTL_MS + 1;
    expect(readMyReports(now).map((r) => r.code)).toEqual(["D-2"]);
  });
  it("최근 10건만 둔다", () => {
    for (let i = 1; i <= 12; i++) saveMyReport(item(i), i * 1000);
    const list = readMyReports(13000);
    expect(list).toHaveLength(10);
    expect(list[0].code).toBe("D-12");
    expect(list.at(-1)?.code).toBe("D-3");
  });
  it("깨진 값은 빈 목록", () => {
    localStorage.setItem(MY_REPORTS_KEY, "{oops");
    expect(readMyReports()).toEqual([]);
    localStorage.setItem(MY_REPORTS_KEY, JSON.stringify([{ code: 1 }, null]));
    expect(readMyReports()).toEqual([]);
  });
  it("저장소가 막혀도 예외 없이 무시한다", () => {
    const spy = vi.spyOn(storage, "setItem").mockImplementation(() => {
      throw new Error("denied");
    });
    expect(() => saveMyReport(item(1))).not.toThrow();
    spy.mockRestore();
  });
  it("상태 주소를 만든다", () => {
    expect(statusHref({ code: "D-1", token: "a/b" })).toBe("/s/D-1?t=a%2Fb");
  });
  it("B-14 이 기기에서 지우기는 다른 QR의 초안도 모두 지운다", () => {
    saveDraft("tkA", { text: "A 구역 글", key: "a" });
    saveDraft("tkB", { text: "B 구역 글", key: "b" });
    localStorage.setItem("dalbit.language", '"en"');
    clearThisDevice("tkA");
    expect(localStorage.getItem("dalbit.draft.tkA")).toBeNull();
    expect(localStorage.getItem("dalbit.draft.tkB")).toBeNull();
    expect(localStorage.getItem("dalbit.language")).toBe('"en"');
  });

  it("B-14 다른 QR의 만료된 초안은 읽을 때 함께 치운다", () => {
    saveDraft("old", { text: "옛 글", key: "o" }, 1000);
    saveDraft("fresh", { text: "새 글", key: "f" }, 1000 + DRAFT_TTL_MS - 5);
    readDraft("other", 1000 + DRAFT_TTL_MS + 1);
    expect(localStorage.getItem("dalbit.draft.old")).toBeNull();
    expect(localStorage.getItem("dalbit.draft.fresh")).not.toBeNull();
  });
});
