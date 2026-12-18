import { expect, test } from "vitest";
import { HANDOFF_POLL_MS, receiptPoll } from "./receipt-poll";

test("최종 회신·처리 안 함에서만 새로 읽기를 멈춘다", () => {
  expect(receiptPoll({ status: "replied", poll_after_ms: 0 })).toBe(0);
  expect(receiptPoll({ status: "hidden", poll_after_ms: 0 })).toBe(0);
  expect(receiptPoll({ status: "replied", poll_after_ms: 15000 })).toBe(0);
});

test("지자체 이관 뒤에도 멈추지 않고, 서버가 준 느린 주기를 따른다", () => {
  expect(receiptPoll({ status: "escalated", poll_after_ms: 15000 })).toBe(15000);
  expect(receiptPoll({ status: "escalated", poll_after_ms: 30000 })).toBe(30000);
});

test("지자체 이관인데 서버가 0을 주면 60초 주기로 잇는다", () => {
  expect(receiptPoll({ status: "escalated", poll_after_ms: 0 })).toBe(HANDOFF_POLL_MS);
  expect(HANDOFF_POLL_MS).toBe(60000);
});

test("접수·확인·조치 중에는 서버가 준 간격을 그대로 쓴다", () => {
  for (const status of ["received", "acked", "resolved"])
    expect(receiptPoll({ status, poll_after_ms: 3000 })).toBe(3000);
});
